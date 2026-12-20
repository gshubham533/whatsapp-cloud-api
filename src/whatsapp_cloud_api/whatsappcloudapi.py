"""WhatsApp Cloud API client."""
import logging
import mimetypes
import os
import uuid
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple, Union

import requests

from . import agent as _agent
from ._http import HttpClient
from .conversation import ConversationStore, InMemoryStore, utcnow, window_status
from .events import IncomingMessage
from .exceptions import WhatsAppError, WindowClosedError
from .messages import (
    AudioMessage,
    ContactsMessage,
    DocumentMessage,
    ImageMessage,
    ListMessage,
    LocationMessage,
    LocationRequestMessage,
    ReactionMessage,
    StickerMessage,
    TemplateMessage,
    TextMessage,
    VideoMessage,
    parse_message,
)
from .webhooks import parse_webhook

logger = logging.getLogger("whatsapp_cloud_api")

DEFAULT_VERSION = "v26.0"

# mimetypes guesses odd extensions for some WhatsApp formats
_EXTENSION_OVERRIDES = {
    "audio/ogg": ".ogg",
    "audio/mpeg": ".mp3",
    "audio/aac": ".aac",
    "audio/amr": ".amr",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "video/3gpp": ".3gp",
    "text/plain": ".txt",
}

_PROFILE_FIELDS = "about,address,description,email,profile_picture_url,websites,vertical"


def _extension_for(mime_type: Optional[str]) -> str:
    base = (mime_type or "").split(";")[0].strip().lower()
    if not base:
        return ""
    if base in _EXTENSION_OVERRIDES:
        return _EXTENSION_OVERRIDES[base]
    return mimetypes.guess_extension(base) or ("." + base.split("/")[-1])


class WhatsApp:
    """Client for one WhatsApp business phone number.

    Args:
        phone_number_id: The phone number id from the WhatsApp Manager / app dashboard.
        bearer_token: A system-user or temporary access token.
        version: Graph API version, e.g. ``"v26.0"``.
        business_account_id: WhatsApp Business Account (WABA) id. Needed for template
            management, the template catalog and listing phone numbers.
        timeout: Seconds before an HTTP request times out.
        raise_on_error: If True, ``send_*`` methods raise ``WhatsAppAPIError`` on Graph
            errors instead of returning the failed ``requests.Response``.
        session: A ``requests.Session`` to reuse (for proxies, retries, testing).
        conversation_store: Where to track the 24-hour window per user.
            ``record_inbound`` creates an ``InMemoryStore`` if none is given.
        enforce_window: Refuse non-template messages to users whose window is known to be closed.
        unknown_window: When enforcing and a user's window is unknown: ``"allow"`` (default) or ``"block"``.
    """

    def __init__(
        self,
        phone_number_id: str,
        bearer_token: str,
        version: str = DEFAULT_VERSION,
        *,
        business_account_id: Optional[str] = None,
        timeout: float = 30,
        raise_on_error: bool = False,
        session: Optional[requests.Session] = None,
        conversation_store: Optional[ConversationStore] = None,
        enforce_window: bool = False,
        unknown_window: str = "allow",
    ) -> None:
        if unknown_window not in ("allow", "block"):
            raise ValueError("unknown_window must be 'allow' or 'block'")
        self.PHONE_NUMBER_ID = phone_number_id
        self.BEARER_TOKEN = bearer_token
        self.VERSION = version
        self.business_account_id = business_account_id
        self.raise_on_error = raise_on_error
        self.conversation_store = conversation_store
        self.enforce_window = enforce_window
        self.unknown_window = unknown_window
        self.http = HttpClient(bearer_token, version, timeout=timeout, session=session)
        self._template_cache: Optional[List[Dict[str, Any]]] = None

    @property
    def phone_number_id(self) -> str:
        return self.PHONE_NUMBER_ID

    def _raise(self, override: Optional[bool]) -> bool:
        return self.raise_on_error if override is None else override

    # ------------------------------------------------------------------ #
    # sending
    # ------------------------------------------------------------------ #

    def _send_message(self, payload: Union[dict, str], raise_on_error: Optional[bool] = None) -> requests.Response:
        kwargs: Dict[str, Any] = {"json": payload} if isinstance(payload, dict) else {
            "data": payload,
            "headers": {"Content-Type": "application/json"},
        }
        return self.http.request(
            "POST", f"{self.PHONE_NUMBER_ID}/messages", raise_on_error=self._raise(raise_on_error), **kwargs
        )

    def send(self, to: str, message: Any, *, raise_on_error: Optional[bool] = None) -> requests.Response:
        """Send any message: a message model or a dict with a ``type`` field.

        Raises ``MessageValidationError`` if the message is invalid and
        ``WindowClosedError`` if window enforcement is on and the window is closed.
        """
        msg = parse_message(message)
        self._check_window(str(to), msg.type)
        return self._send_message(msg.to_payload(str(to)), raise_on_error)

    @staticmethod
    def message_id(response: requests.Response) -> Optional[str]:
        """Extract the sent message's wamid from a send response."""
        try:
            return response.json()["messages"][0]["id"]
        except (ValueError, KeyError, IndexError, TypeError):
            return None

    # --- original methods (signatures unchanged) ------------------------ #

    def send_text_message(self, to: str, message: str, preview_url: bool = False, reply_to_message_id: Optional[str] = None) -> requests.Response:
        return self.send(to, TextMessage(body=message, preview_url=preview_url, reply_to_message_id=reply_to_message_id))

    def send_react_to_message(self, to: str, reply_to_message_id: str, emoji: str) -> requests.Response:
        return self.send(to, ReactionMessage(message_id=reply_to_message_id, emoji=emoji))

    def send_image_message(self, to: str, image_id_or_url: str, caption: Optional[str] = None, reply_to_message_id: Optional[str] = None) -> requests.Response:
        return self.send(to, ImageMessage(id_or_url=image_id_or_url, caption=caption, reply_to_message_id=reply_to_message_id))

    def send_audio_message(self, to: str, aduio_id_or_url: str, reply_to_message_id: Optional[str] = None) -> requests.Response:
        # parameter name keeps its original spelling for keyword-argument compatibility
        return self.send(to, AudioMessage(id_or_url=aduio_id_or_url, reply_to_message_id=reply_to_message_id))

    def send_video_message(self, to: str, video_id_or_url: str, caption: Optional[str] = None, reply_to_message_id: Optional[str] = None) -> requests.Response:
        return self.send(to, VideoMessage(id_or_url=video_id_or_url, caption=caption, reply_to_message_id=reply_to_message_id))

    def send_document_message(self, to: str, document_id_or_url: str, filename: str = "Document", caption: Optional[str] = None, reply_to_message_id: Optional[str] = None) -> requests.Response:
        return self.send(
            to,
            DocumentMessage(id_or_url=document_id_or_url, filename=filename, caption=caption, reply_to_message_id=reply_to_message_id),
        )

    def send_media_message(self, to: str, media_type: str, media_id_or_url: str, caption: Optional[str] = None, file_name: str = "Document", reply_to_message_id: Optional[str] = None) -> requests.Response:
        media_type = media_type.lower()
        data: Dict[str, Any] = {"type": media_type, "id_or_url": media_id_or_url, "reply_to_message_id": reply_to_message_id}
        if media_type in ("image", "video", "document") and caption:
            data["caption"] = caption
        if media_type == "document":
            data["filename"] = file_name
        return self.send(to, data)

    # --- new message types --------------------------------------------- #

    def send_sticker_message(self, to: str, sticker_id_or_url: str, reply_to_message_id: Optional[str] = None) -> requests.Response:
        return self.send(to, StickerMessage(id_or_url=sticker_id_or_url, reply_to_message_id=reply_to_message_id))

    def send_location(self, to: str, latitude: float, longitude: float, name: Optional[str] = None, address: Optional[str] = None, reply_to_message_id: Optional[str] = None) -> requests.Response:
        return self.send(to, LocationMessage(latitude=latitude, longitude=longitude, name=name, address=address, reply_to_message_id=reply_to_message_id))

    def send_contacts(self, to: str, contacts: List[Dict[str, Any]], reply_to_message_id: Optional[str] = None) -> requests.Response:
        """``contacts``: list of ``{"formatted_name", "phones": [{"phone"}], ...}`` (see ``ContactCard``)."""
        return self.send(to, ContactsMessage(contacts=contacts, reply_to_message_id=reply_to_message_id))  # type: ignore[arg-type]

    def send_template_message(
        self,
        to: str,
        name: str,
        language_code: str = "en_US",
        components: Optional[List[Dict[str, Any]]] = None,
        *,
        body_params: Optional[Union[List[str], Dict[str, str]]] = None,
        header: Optional[Dict[str, Any]] = None,
        buttons: Optional[List[Dict[str, Any]]] = None,
        cards: Optional[List[Dict[str, Any]]] = None,
        reply_to_message_id: Optional[str] = None,
    ) -> requests.Response:
        """``cards`` is for carousel templates: one ``{"header", "body_params"?, "buttons"?}`` per card, in order."""
        return self.send(
            to,
            TemplateMessage(
                name=name,
                language=language_code,
                components=components,
                body_params=body_params,
                header=header,  # type: ignore[arg-type]
                buttons=buttons,  # type: ignore[arg-type]
                cards=cards,  # type: ignore[arg-type]
                reply_to_message_id=reply_to_message_id,
            ),
        )

    def send_reply_buttons(
        self,
        to: str,
        body: str,
        buttons: Sequence[Union[Tuple[str, str], Dict[str, str]]],
        header: Optional[Union[str, Dict[str, Any]]] = None,
        footer: Optional[str] = None,
        reply_to_message_id: Optional[str] = None,
    ) -> requests.Response:
        """``buttons``: up to 3 of ``(id, title)`` tuples or ``{"id", "title"}`` dicts."""
        items = [b if isinstance(b, dict) else {"id": b[0], "title": b[1]} for b in buttons]
        return self.send(to, {"type": "buttons", "body": body, "buttons": items, "header": header, "footer": footer, "reply_to_message_id": reply_to_message_id})

    def send_list_message(
        self,
        to: str,
        body: str,
        button_text: str,
        sections: List[Dict[str, Any]],
        header: Optional[str] = None,
        footer: Optional[str] = None,
        reply_to_message_id: Optional[str] = None,
    ) -> requests.Response:
        """``sections``: ``[{"title": "...", "rows": [{"id", "title", "description"?}]}]`` (max 10 rows total)."""
        return self.send(to, ListMessage(body=body, button_text=button_text, sections=sections, header=header, footer=footer, reply_to_message_id=reply_to_message_id))  # type: ignore[arg-type]

    def send_cta_url(self, to: str, body: str, display_text: str, url: str, header: Optional[Union[str, Dict[str, Any]]] = None, footer: Optional[str] = None, reply_to_message_id: Optional[str] = None) -> requests.Response:
        return self.send(to, {"type": "cta_url", "body": body, "display_text": display_text, "url": url, "header": header, "footer": footer, "reply_to_message_id": reply_to_message_id})

    def send_location_request(self, to: str, body: str, reply_to_message_id: Optional[str] = None) -> requests.Response:
        return self.send(to, LocationRequestMessage(body=body, reply_to_message_id=reply_to_message_id))

    def send_flow_message(self, to: str, body: str, flow_cta: str, *, flow_id: Optional[str] = None, flow_name: Optional[str] = None, flow_token: Optional[str] = None, flow_action: str = "navigate", screen: Optional[str] = None, data: Optional[Dict[str, Any]] = None, mode: str = "published", header: Optional[Union[str, Dict[str, Any]]] = None, footer: Optional[str] = None) -> requests.Response:
        return self.send(
            to,
            {
                "type": "flow", "body": body, "flow_cta": flow_cta, "flow_id": flow_id, "flow_name": flow_name,
                "flow_token": flow_token, "flow_action": flow_action, "screen": screen, "data": data,
                "mode": mode, "header": header, "footer": footer,
            },
        )

    def mark_as_read(self, message_id: str, typing_indicator: bool = False, *, raise_on_error: Optional[bool] = None) -> requests.Response:
        """Mark a received message as read (blue ticks); optionally show a typing indicator
        for up to 25 seconds or until you reply."""
        payload: Dict[str, Any] = {"messaging_product": "whatsapp", "status": "read", "message_id": message_id}
        if typing_indicator:
            payload["typing_indicator"] = {"type": "text"}
        return self._send_message(payload, raise_on_error)

    # ------------------------------------------------------------------ #
    # conversation window
    # ------------------------------------------------------------------ #

    def record_inbound(self, events_or_payload: Union[Dict[str, Any], Iterable[Any]]) -> int:
        """Update the 24-hour window from a webhook body or parsed events. Returns messages recorded."""
        if self.conversation_store is None:
            self.conversation_store = InMemoryStore()
        events = parse_webhook(events_or_payload) if isinstance(events_or_payload, dict) else list(events_or_payload)
        count = 0
        for e in events:
            if isinstance(e, IncomingMessage) and e.from_:
                self.conversation_store.set_last_inbound(e.from_, e.timestamp or utcnow())
                count += 1
        return count

    def conversation_window(self, to: str, now: Optional[datetime] = None) -> Dict[str, Any]:
        """``{"known", "open", "last_inbound_at", "expires_at"}`` for a user."""
        last = self.conversation_store.get_last_inbound(str(to)) if self.conversation_store else None
        return window_status(last, now)

    def _check_window(self, to: str, message_type: str) -> None:
        if not self.enforce_window or message_type == "template":
            return
        status = self.conversation_window(to)
        if status["open"]:
            return
        if not status["known"]:
            if self.unknown_window == "allow":
                logger.debug("conversation window for %s unknown; sending anyway", to)
                return
            reason = "no message from this user has been recorded, so the 24-hour window is not known to be open"
        else:
            reason = f"the 24-hour customer service window closed at {status['expires_at']}"
        names = self._cached_template_names()
        hint = f" Available templates: {', '.join(names)}." if names else ""
        raise WindowClosedError(
            f"Cannot send a '{message_type}' message to {to}: {reason}. "
            f"Only approved template messages can be sent; use type 'template'.{hint}",
            to=to,
            templates=names,
        )

    def _cached_template_names(self) -> List[str]:
        if self._template_cache is None and self.business_account_id:
            try:
                self.template_catalog()
            except (WhatsAppError, requests.RequestException):
                return []
        return [f"{t['name']} ({t['language']})" for t in (self._template_cache or [])]

    # ------------------------------------------------------------------ #
    # media
    # ------------------------------------------------------------------ #

    def upload_media(self, file_name: str, file_binary: bytes, mime_type: str, return_request: bool = False) -> Union[Optional[str], requests.Response]:
        """Upload bytes; returns the media id (or None on failure), or the raw response if ``return_request``."""
        response = self.http.request(
            "POST",
            f"{self.PHONE_NUMBER_ID}/media",
            data={"messaging_product": "whatsapp"},
            files=[("file", (file_name, file_binary, mime_type))],
            raise_on_error=self.raise_on_error and not return_request,
        )
        if return_request:
            return response
        try:
            return response.json().get("id")
        except ValueError:
            return None

    def upload_media_file(self, path: str, mime_type: Optional[str] = None) -> str:
        """Upload a local file and return its media id. Raises WhatsAppAPIError on failure."""
        mime_type = mime_type or mimetypes.guess_type(path)[0]
        if not mime_type:
            raise WhatsAppError(f"cannot guess the MIME type of {path!r}; pass mime_type")
        with open(path, "rb") as fh:
            data = fh.read()
        body = self.http.json(
            "POST",
            f"{self.PHONE_NUMBER_ID}/media",
            data={"messaging_product": "whatsapp"},
            files=[("file", (os.path.basename(path), data, mime_type))],
        )
        return body["id"]

    def get_media_info(self, media_id: str) -> Dict[str, Any]:
        """``{"url", "mime_type", "sha256", "file_size", "id"}``. The url expires after ~5 minutes."""
        return self.http.json("GET", media_id)

    def download_media(self, media_id: str) -> bytes:
        info = self.get_media_info(media_id)
        return self.http.request("GET", info["url"], raise_on_error=True).content

    def download_media_to(self, media_id: str, path_or_dir: str = ".") -> str:
        """Download media to a file path, or into a directory with a generated name. Returns the path."""
        info = self.get_media_info(media_id)
        content = self.http.request("GET", info["url"], raise_on_error=True).content
        return self._write_media(content, info, path_or_dir)

    @staticmethod
    def _write_media(content: bytes, info: Dict[str, Any], path_or_dir: str) -> str:
        mime = info.get("mime_type") or "application/octet-stream"
        if os.path.isdir(path_or_dir) or path_or_dir.endswith(("/", os.sep)):
            media_type = mime.split("/")[0]
            name = f"whatsapp_{media_type}_{uuid.uuid4()}{_extension_for(mime)}"
            path = os.path.join(path_or_dir, name)
        else:
            path = path_or_dir
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(content)
        return path

    def delete_media(self, media_id: str) -> bool:
        body = self.http.json("DELETE", media_id, params={"phone_number_id": self.PHONE_NUMBER_ID})
        return bool(body.get("success"))

    def get_media_url(self, media_id: str, get_all_media_details: bool = False) -> Union[str, Dict[str, Any]]:
        """Legacy helper: download to ``media/<type>/`` and return the local path,
        or the media details dict if ``get_all_media_details``."""
        info = self.get_media_info(media_id)
        if get_all_media_details:
            return info
        content = self.http.request("GET", info["url"], raise_on_error=True).content
        media_type = (info.get("mime_type") or "application/x").split("/")[0]
        return self._write_media(content, info, os.path.join("media", media_type) + "/")

    # ------------------------------------------------------------------ #
    # template media upload (Resumable Upload API)
    # ------------------------------------------------------------------ #

    def upload_template_media(self, mime_type: str, binary_data: bytes, app_id: str = "app", file_name: Optional[str] = None) -> str:
        """Upload a sample file for a media template header; returns the header handle."""
        params = {"file_length": len(binary_data), "file_type": mime_type}
        if file_name:
            params["file_name"] = file_name
        session = self.http.json("POST", f"{app_id}/uploads", params=params, auth_scheme="OAuth")
        body = self.http.json(
            "POST",
            session["id"],
            data=binary_data,
            headers={"file_offset": "0", "Content-Type": mime_type},
            auth_scheme="OAuth",
        )
        return body["h"]

    def _get_header_handle(self, mime_type: str, binary_data: bytes) -> str:
        return self.upload_template_media(mime_type, binary_data)

    # ------------------------------------------------------------------ #
    # business management
    # ------------------------------------------------------------------ #

    def _waba(self) -> str:
        if not self.business_account_id:
            raise WhatsAppError("this needs business_account_id: pass it to WhatsApp(..., business_account_id=...)")
        return self.business_account_id

    def _paginate(self, path: str, params: Dict[str, Any]) -> List[Dict[str, Any]]:
        items: List[Dict[str, Any]] = []
        body = self.http.json("GET", path, params=params)
        while True:
            items.extend(body.get("data") or [])
            nxt = (body.get("paging") or {}).get("next")
            if not nxt:
                return items
            body = self.http.json("GET", nxt)

    def list_templates(self, name: Optional[str] = None, status: Optional[str] = None, language: Optional[str] = None, page_size: int = 100) -> List[Dict[str, Any]]:
        params: Dict[str, Any] = {"limit": page_size}
        if name:
            params["name"] = name
        if status:
            params["status"] = status
        if language:
            params["language"] = language
        return self._paginate(f"{self._waba()}/message_templates", params)

    def get_template(self, template_id: str) -> Dict[str, Any]:
        return self.http.json("GET", template_id)

    def create_template(self, name: str, category: str, language: str, components: List[Dict[str, Any]], *, parameter_format: Optional[str] = None, allow_category_change: Optional[bool] = None) -> Dict[str, Any]:
        """Submit a template for review. Returns ``{"id", "status", "category"}``."""
        body: Dict[str, Any] = {"name": name, "category": category.upper(), "language": language, "components": components}
        if parameter_format:
            body["parameter_format"] = parameter_format.upper()
        if allow_category_change is not None:
            body["allow_category_change"] = allow_category_change
        self._template_cache = None
        return self.http.json("POST", f"{self._waba()}/message_templates", json=body)

    def delete_template(self, name: str, hsm_id: Optional[str] = None) -> bool:
        params = {"name": name}
        if hsm_id:
            params["hsm_id"] = hsm_id
        self._template_cache = None
        return bool(self.http.json("DELETE", f"{self._waba()}/message_templates", params=params).get("success"))

    def template_catalog(self, refresh: bool = False) -> List[Dict[str, Any]]:
        """Approved templates summarised for agents (name, language, variables, buttons). Cached."""
        if self._template_cache is None or refresh:
            templates = self.list_templates(status="APPROVED")
            self._template_cache = [_agent.summarize_template(t) for t in templates]
        return self._template_cache

    def get_business_profile(self, fields: str = _PROFILE_FIELDS) -> Dict[str, Any]:
        body = self.http.json("GET", f"{self.PHONE_NUMBER_ID}/whatsapp_business_profile", params={"fields": fields})
        data = body.get("data") or [{}]
        return data[0]

    def update_business_profile(self, **fields: Any) -> bool:
        """e.g. ``update_business_profile(about="...", websites=["https://..."], vertical="RETAIL")``."""
        payload = {"messaging_product": "whatsapp", **fields}
        return bool(self.http.json("POST", f"{self.PHONE_NUMBER_ID}/whatsapp_business_profile", json=payload).get("success"))

    def list_phone_numbers(self) -> List[Dict[str, Any]]:
        return self._paginate(f"{self._waba()}/phone_numbers", {})

    def get_phone_number(self, fields: Optional[str] = None) -> Dict[str, Any]:
        params = {"fields": fields} if fields else None
        return self.http.json("GET", self.PHONE_NUMBER_ID, params=params)

    # ------------------------------------------------------------------ #
    # agents
    # ------------------------------------------------------------------ #

    def as_tools(self, format: str = "anthropic", include_templates: bool = True, include_window_tool: Optional[bool] = None) -> List[Dict[str, Any]]:
        """Tool definitions for an LLM: one ``send_whatsapp_message`` tool (plus
        ``get_conversation_window`` when a conversation store is configured)."""
        return _agent.as_tools(self, format=format, include_templates=include_templates, include_window_tool=include_window_tool)  # type: ignore[arg-type]

    def handle_tool_call(self, name: str, tool_input: Any) -> Dict[str, Any]:
        """Run a tool call from ``as_tools``. Returns ``{"ok": True, "message_id"}`` or
        ``{"ok": False, "error"}`` with an error the model can act on."""
        return _agent.handle_tool_call(self, name, tool_input)


class _MessageData:
    """Backward-compatible payload builder (pre-0.1.0 API). Prefer the models in ``messages``."""

    def __init__(self, to: str):
        self.to = to

    def text_message(self, text: str, preview_url: bool = False, reply_to_message_id: Optional[str] = None) -> dict:
        return TextMessage(body=text, preview_url=preview_url, reply_to_message_id=reply_to_message_id).to_payload(self.to)

    def react_to_message(self, reply_to_message_id: str, emoji: str) -> dict:
        return ReactionMessage(message_id=reply_to_message_id, emoji=emoji).to_payload(self.to)

    def image_message(self, image_id_or_url: str, caption: Optional[str] = None, reply_to_message_id: Optional[str] = None) -> dict:
        return ImageMessage(id_or_url=image_id_or_url, caption=caption, reply_to_message_id=reply_to_message_id).to_payload(self.to)

    def audio_message(self, audio_id_or_url: str, reply_to_message_id: Optional[str] = None) -> dict:
        return AudioMessage(id_or_url=audio_id_or_url, reply_to_message_id=reply_to_message_id).to_payload(self.to)

    def video_message(self, video_id_or_url: str, caption: Optional[str] = None, reply_to_message_id: Optional[str] = None) -> dict:
        return VideoMessage(id_or_url=video_id_or_url, caption=caption, reply_to_message_id=reply_to_message_id).to_payload(self.to)

    def document_message(self, document_id_or_url: str, filename: str = "Document", caption: Optional[str] = None, reply_to_message_id: Optional[str] = None) -> dict:
        return DocumentMessage(id_or_url=document_id_or_url, filename=filename, caption=caption, reply_to_message_id=reply_to_message_id).to_payload(self.to)


__all__ = ["WhatsApp", "DEFAULT_VERSION"]
