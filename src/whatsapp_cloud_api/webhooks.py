"""Framework-agnostic webhook helpers.

Flask example::

    @app.get("/webhook")
    def verify():
        challenge = verify_subscription(request.args, VERIFY_TOKEN)
        return (challenge, 200) if challenge else ("forbidden", 403)

    @app.post("/webhook")
    def receive():
        if not verify_signature(request.get_data(), request.headers.get("X-Hub-Signature-256"), APP_SECRET):
            return "bad signature", 401
        for event in parse_webhook(request.get_json()):
            ...
        return "ok", 200
"""
import hashlib
import hmac
from typing import Any, Dict, List, Mapping, Optional, Union

from .events import IncomingMessage, OtherEvent, StatusUpdate, build_incoming_message, build_status_update
from .exceptions import WebhookSignatureError

Event = Union[IncomingMessage, StatusUpdate, OtherEvent]


def verify_subscription(params: Mapping[str, Any], verify_token: str) -> Optional[str]:
    """Handle Meta's GET verification handshake.

    Pass the request's query parameters. Returns the ``hub.challenge`` string
    to echo back with HTTP 200, or ``None`` if the token doesn't match
    (respond 403).
    """
    mode = params.get("hub.mode")
    token = params.get("hub.verify_token")
    challenge = params.get("hub.challenge")
    if mode == "subscribe" and token is not None and hmac.compare_digest(str(token), str(verify_token)):
        return str(challenge) if challenge is not None else ""
    return None


def compute_signature(raw_body: bytes, app_secret: str) -> str:
    digest = hmac.new(app_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def verify_signature(raw_body: bytes, signature_header: Optional[str], app_secret: str) -> bool:
    """Check the X-Hub-Signature-256 header against the *raw* request body."""
    if not signature_header or not app_secret:
        return False
    if isinstance(raw_body, str):
        raw_body = raw_body.encode("utf-8")
    return hmac.compare_digest(compute_signature(raw_body, app_secret), signature_header.strip())


def require_signature(raw_body: bytes, signature_header: Optional[str], app_secret: str) -> None:
    """Like verify_signature, but raises WebhookSignatureError on mismatch."""
    if not verify_signature(raw_body, signature_header, app_secret):
        raise WebhookSignatureError("X-Hub-Signature-256 does not match the request body")


def parse_webhook(payload: Dict[str, Any]) -> List[Event]:
    """Flatten a webhook body into a list of typed events.

    Never raises on unknown content: anything unrecognised becomes an
    ``OtherEvent`` (or an ``IncomingMessage`` with its ``type`` and ``raw``).
    """
    events: List[Event] = []
    if not isinstance(payload, dict):
        return events
    for entry in payload.get("entry") or []:
        for change in (entry or {}).get("changes") or []:
            field = change.get("field")
            value = change.get("value") or {}
            if field != "messages":
                events.append(OtherEvent(field=field, value=value, raw=change))
                continue
            metadata = value.get("metadata") or {}
            contacts = value.get("contacts") or []
            handled = False
            for msg in value.get("messages") or []:
                events.append(build_incoming_message(msg, metadata, contacts))
                handled = True
            for st in value.get("statuses") or []:
                events.append(build_status_update(st, metadata))
                handled = True
            if not handled:
                events.append(
                    OtherEvent(
                        field=field,
                        value=value,
                        phone_number_id=metadata.get("phone_number_id"),
                        display_phone_number=metadata.get("display_phone_number"),
                        raw=change,
                    )
                )
    return events


def incoming_messages(payload: Dict[str, Any]) -> List[IncomingMessage]:
    """Shortcut: only the user messages from a webhook body."""
    return [e for e in parse_webhook(payload) if isinstance(e, IncomingMessage)]
