"""Typed inbound webhook events, plus conversion into LLM-ready content."""
import base64
import json
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

if TYPE_CHECKING:  # pragma: no cover
    from .whatsappcloudapi import WhatsApp


def _ts(value: Any) -> Optional[datetime]:
    try:
        return datetime.fromtimestamp(int(value), tz=timezone.utc)
    except (TypeError, ValueError):
        return None


class _Event(BaseModel):
    model_config = ConfigDict(populate_by_name=True, arbitrary_types_allowed=True)

    phone_number_id: Optional[str] = Field(default=None, description="Your business phone number id that received the event.")
    display_phone_number: Optional[str] = None
    raw: Dict[str, Any] = Field(default_factory=dict, repr=False)


class MediaInfo(BaseModel):
    id: str
    mime_type: Optional[str] = None
    sha256: Optional[str] = None
    caption: Optional[str] = None
    filename: Optional[str] = None
    voice: Optional[bool] = None
    animated: Optional[bool] = None


class InteractiveReply(BaseModel):
    type: str  # button_reply | list_reply | nfm_reply
    id: Optional[str] = None
    title: Optional[str] = None
    description: Optional[str] = None
    flow_name: Optional[str] = None
    response: Optional[Dict[str, Any]] = Field(default=None, description="Parsed nfm_reply.response_json for flow replies.")


class ButtonReply(BaseModel):
    """A tap on a template quick-reply button."""

    text: Optional[str] = None
    payload: Optional[str] = None


class Reaction(BaseModel):
    message_id: Optional[str] = None
    emoji: Optional[str] = None


class MessageContext(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    from_: Optional[str] = Field(default=None, alias="from")
    id: Optional[str] = None
    forwarded: Optional[bool] = None
    frequently_forwarded: Optional[bool] = None


class Location(BaseModel):
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    name: Optional[str] = None
    address: Optional[str] = None
    url: Optional[str] = None


class WebhookError(BaseModel):
    code: Optional[int] = None
    title: Optional[str] = None
    message: Optional[str] = None
    details: Optional[str] = None


MEDIA_TYPES = ("image", "audio", "video", "document", "sticker")


class IncomingMessage(_Event):
    """A message a user sent to your business number."""

    kind: Literal["message"] = "message"
    id: str
    from_: str = Field(alias="from", description="Sender's WhatsApp ID (phone number).")
    timestamp: Optional[datetime] = None
    type: str
    profile_name: Optional[str] = None
    text: Optional[str] = None
    media: Optional[MediaInfo] = None
    location: Optional[Location] = None
    contacts: List[Dict[str, Any]] = Field(default_factory=list)
    interactive: Optional[InteractiveReply] = None
    button: Optional[ButtonReply] = None
    reaction: Optional[Reaction] = None
    context: Optional[MessageContext] = None
    referral: Optional[Dict[str, Any]] = None
    errors: List[WebhookError] = Field(default_factory=list)

    @property
    def reply_id(self) -> Optional[str]:
        """The id/payload of the button or list row the user picked, if any."""
        if self.interactive and self.interactive.type in ("button_reply", "list_reply"):
            return self.interactive.id
        if self.button:
            return self.button.payload
        return None

    # ------------------------------------------------------------------ #
    # LLM conversion
    # ------------------------------------------------------------------ #

    def to_llm_text(self) -> str:
        """A single-line, model-readable description of the message."""
        parts: List[str] = []
        if self.context and self.context.id:
            parts.append(f"[Replying to message {self.context.id}]")
        t = self.type
        if t == "text":
            parts.append(self.text or "")
        elif t == "interactive" and self.interactive:
            i = self.interactive
            if i.type == "button_reply":
                parts.append(f'[User tapped button "{i.title}" (id={i.id})]')
            elif i.type == "list_reply":
                desc = f" - {i.description}" if i.description else ""
                parts.append(f'[User selected list option "{i.title}"{desc} (id={i.id})]')
            elif i.type == "nfm_reply":
                parts.append(f"[User submitted flow{' ' + i.flow_name if i.flow_name else ''}: {json.dumps(i.response or {}, ensure_ascii=False)}]")
            else:
                parts.append(f"[Interactive reply: {i.type}]")
        elif t == "button" and self.button:
            parts.append(f'[User tapped template button "{self.button.text}" (payload={self.button.payload})]')
        elif t in MEDIA_TYPES and self.media:
            label = "voice note" if (t == "audio" and self.media.voice) else t
            extra = f' "{self.media.filename}"' if self.media.filename else ""
            parts.append(f"[User sent {label}{extra} ({self.media.mime_type}, media_id={self.media.id})]")
            if self.media.caption:
                parts.append(f"Caption: {self.media.caption}")
        elif t == "location" and self.location:
            loc = self.location
            name = f" {loc.name}" if loc.name else ""
            addr = f", {loc.address}" if loc.address else ""
            parts.append(f"[User shared location{name}{addr}: {loc.latitude},{loc.longitude}]")
        elif t == "contacts":
            names = [c.get("name", {}).get("formatted_name", "?") for c in self.contacts]
            parts.append(f"[User shared contact(s): {', '.join(names)}]")
        elif t == "reaction" and self.reaction:
            if self.reaction.emoji:
                parts.append(f"[User reacted {self.reaction.emoji} to message {self.reaction.message_id}]")
            else:
                parts.append(f"[User removed their reaction from message {self.reaction.message_id}]")
        else:
            detail = f": {self.errors[0].title}" if self.errors else ""
            parts.append(f"[Unsupported message type '{t}'{detail}]")
        return " ".join(p for p in parts if p)

    def to_llm_content(
        self,
        client: "Optional[WhatsApp]" = None,
        include_media: bool = False,
        format: Literal["anthropic", "openai"] = "anthropic",
    ) -> List[Dict[str, Any]]:
        """Content blocks for an LLM user turn.

        With ``include_media=True`` and a ``client``, images (and stickers) are
        downloaded and attached as base64 image blocks for vision models.
        Other media is described in text with its media id, so your agent can
        fetch or transcribe it.
        """
        blocks: List[Dict[str, Any]] = [{"type": "text", "text": self.to_llm_text()}]
        if (
            include_media
            and client is not None
            and self.media
            and self.type in ("image", "sticker")
        ):
            data = client.download_media(self.media.id)
            mime = (self.media.mime_type or "image/jpeg").split(";")[0].strip()
            b64 = base64.b64encode(data).decode("ascii")
            if format == "openai":
                blocks.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}})
            else:
                blocks.append({"type": "image", "source": {"type": "base64", "media_type": mime, "data": b64}})
        return blocks


class StatusUpdate(_Event):
    """A delivery status for a message you sent: sent, delivered, read or failed."""

    kind: Literal["status"] = "status"
    id: str = Field(description="wamid of the message this status is for.")
    status: str
    timestamp: Optional[datetime] = None
    recipient_id: Optional[str] = None
    conversation: Optional[Dict[str, Any]] = None
    pricing: Optional[Dict[str, Any]] = None
    errors: List[WebhookError] = Field(default_factory=list)

    @property
    def failed(self) -> bool:
        return self.status == "failed"


class OtherEvent(_Event):
    """Any webhook change this library doesn't model (template status, account updates, ...)."""

    kind: Literal["other"] = "other"
    field: Optional[str] = None
    value: Dict[str, Any] = Field(default_factory=dict)


# --------------------------------------------------------------------------- #
# builders from raw webhook JSON
# --------------------------------------------------------------------------- #


def _errors(items: Any) -> List[WebhookError]:
    out = []
    for e in items or []:
        if not isinstance(e, dict):
            continue
        details = e.get("error_data", {}).get("details") if isinstance(e.get("error_data"), dict) else None
        out.append(WebhookError(code=e.get("code"), title=e.get("title"), message=e.get("message"), details=details))
    return out


def build_incoming_message(msg: Dict[str, Any], metadata: Dict[str, Any], contacts: List[Dict[str, Any]]) -> IncomingMessage:
    t = msg.get("type", "unknown")
    profile_name = None
    for c in contacts or []:
        if c.get("wa_id") == msg.get("from"):
            profile_name = (c.get("profile") or {}).get("name")
    if profile_name is None and contacts:
        profile_name = (contacts[0].get("profile") or {}).get("name")

    fields: Dict[str, Any] = {
        "id": msg.get("id", ""),
        "from": msg.get("from", ""),
        "timestamp": _ts(msg.get("timestamp")),
        "type": t,
        "profile_name": profile_name,
        "phone_number_id": metadata.get("phone_number_id"),
        "display_phone_number": metadata.get("display_phone_number"),
        "errors": _errors(msg.get("errors")),
        "raw": msg,
    }
    if t == "text":
        fields["text"] = (msg.get("text") or {}).get("body")
    elif t in MEDIA_TYPES and isinstance(msg.get(t), dict) and msg[t].get("id"):
        m = msg[t]
        fields["media"] = MediaInfo(**{k: m.get(k) for k in MediaInfo.model_fields if k in m})
    elif t == "location":
        fields["location"] = Location(**{k: v for k, v in (msg.get("location") or {}).items() if k in Location.model_fields})
    elif t == "contacts":
        fields["contacts"] = msg.get("contacts") or []
    elif t == "interactive":
        i = msg.get("interactive") or {}
        itype = i.get("type", "")
        body = i.get(itype) or {}
        reply = InteractiveReply(type=itype, id=body.get("id"), title=body.get("title"), description=body.get("description"))
        if itype == "nfm_reply":
            reply.flow_name = body.get("name")
            try:
                reply.response = json.loads(body.get("response_json") or "{}")
            except (TypeError, ValueError):
                reply.response = {"response_json": body.get("response_json")}
        fields["interactive"] = reply
    elif t == "button":
        b = msg.get("button") or {}
        fields["button"] = ButtonReply(text=b.get("text"), payload=b.get("payload"))
    elif t == "reaction":
        r = msg.get("reaction") or {}
        fields["reaction"] = Reaction(message_id=r.get("message_id"), emoji=r.get("emoji"))
    if isinstance(msg.get("context"), dict):
        fields["context"] = MessageContext.model_validate(msg["context"])
    if isinstance(msg.get("referral"), dict):
        fields["referral"] = msg["referral"]
    return IncomingMessage.model_validate(fields)


def build_status_update(st: Dict[str, Any], metadata: Dict[str, Any]) -> StatusUpdate:
    return StatusUpdate(
        id=st.get("id", ""),
        status=st.get("status", "unknown"),
        timestamp=_ts(st.get("timestamp")),
        recipient_id=st.get("recipient_id"),
        conversation=st.get("conversation"),
        pricing=st.get("pricing"),
        errors=_errors(st.get("errors")),
        phone_number_id=metadata.get("phone_number_id"),
        display_phone_number=metadata.get("display_phone_number"),
        raw=st,
    )
