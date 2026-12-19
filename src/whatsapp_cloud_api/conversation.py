"""Track WhatsApp's 24-hour customer service window per user.

Free-form messages (text, buttons, media, ...) are only accepted within 24
hours of the user's last inbound message. Outside it, only approved templates
work. Feed inbound webhook events to the store (``WhatsApp.record_inbound``)
and the client can tell you, or your agent, which kinds are allowed.

Implement ``ConversationStore`` to back this with Redis or a database::

    class RedisStore:
        def get_last_inbound(self, wa_id): ...
        def set_last_inbound(self, wa_id, ts): ...
"""
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from typing_extensions import Protocol, runtime_checkable

WINDOW = timedelta(hours=24)


@runtime_checkable
class ConversationStore(Protocol):
    def get_last_inbound(self, wa_id: str) -> Optional[datetime]: ...

    def set_last_inbound(self, wa_id: str, ts: datetime) -> None: ...


class InMemoryStore:
    """Process-local, thread-safe store. Lost on restart: use a shared store in production."""

    def __init__(self) -> None:
        self._data: Dict[str, datetime] = {}
        self._lock = threading.Lock()

    def get_last_inbound(self, wa_id: str) -> Optional[datetime]:
        with self._lock:
            return self._data.get(normalize_wa_id(wa_id))

    def set_last_inbound(self, wa_id: str, ts: datetime) -> None:
        key = normalize_wa_id(wa_id)
        with self._lock:
            current = self._data.get(key)
            if current is None or ts > current:
                self._data[key] = ts


def normalize_wa_id(wa_id: str) -> str:
    """'+91 99999-99999' -> '919999999999' so lookups match webhook 'from' values."""
    return "".join(ch for ch in str(wa_id) if ch.isdigit())


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def window_status(last_inbound: Optional[datetime], now: Optional[datetime] = None) -> Dict[str, Any]:
    """``{"known", "open", "last_inbound_at", "expires_at"}``. ``open`` is None when unknown."""
    now = now or utcnow()
    if last_inbound is None:
        return {"known": False, "open": None, "last_inbound_at": None, "expires_at": None}
    if last_inbound.tzinfo is None:
        last_inbound = last_inbound.replace(tzinfo=timezone.utc)
    expires = last_inbound + WINDOW
    return {
        "known": True,
        "open": now < expires,
        "last_inbound_at": last_inbound.isoformat(),
        "expires_at": expires.isoformat(),
    }
