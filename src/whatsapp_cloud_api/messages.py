"""Typed outgoing WhatsApp messages.

Every message kind is a Pydantic model with a ``type`` discriminator, and
``OutgoingMessage`` is the union of all of them. WhatsApp's limits (button
counts, title lengths, ...) are encoded as field constraints, so invalid
messages are rejected *before* a request is made, and the generated JSON
Schema tells an LLM exactly what is allowed.

    >>> msg = parse_message({"type": "buttons", "body": "Confirm?",
    ...                      "buttons": [{"id": "yes", "title": "Yes"}]})
    >>> msg.to_payload("919999999999")["interactive"]["type"]
    'button'
"""
from typing import Any, Dict, List, Literal, Optional, Union

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    ValidationError,
    field_validator,
    model_validator,
)
from typing_extensions import Annotated

from .exceptions import MessageValidationError

# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #


def is_url(value: str) -> bool:
    return value.startswith("http://") or value.startswith("https://")


def media_object(id_or_url: str, **extra: Any) -> Dict[str, Any]:
    """``{"link": url}`` for URLs, ``{"id": media_id}`` otherwise, plus non-None extras."""
    obj: Dict[str, Any] = {"link" if is_url(id_or_url) else "id": id_or_url}
    obj.update({k: v for k, v in extra.items() if v is not None})
    return obj


IdOrUrl = Annotated[
    str,
    Field(
        min_length=1,
        description="A media ID returned by upload_media, or a public http(s) URL to the file.",
    ),
]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Message(_Model):
    reply_to_message_id: Optional[str] = Field(
        default=None,
        description="Optional: the wamid of a message to quote-reply to.",
    )

    def _content(self) -> Dict[str, Any]:  # pragma: no cover - abstract
        raise NotImplementedError

    def to_payload(self, to: str) -> Dict[str, Any]:
        """Build the JSON body for POST /{phone-number-id}/messages."""
        payload: Dict[str, Any] = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": str(to),
        }
        payload.update(self._content())
        if self.reply_to_message_id:
            payload["context"] = {"message_id": self.reply_to_message_id}
        return payload


# --------------------------------------------------------------------------- #
# basic messages
# --------------------------------------------------------------------------- #


class TextMessage(_Message):
    """Plain text. Use for normal conversational replies when no structured choice is needed."""

    type: Literal["text"] = "text"
    body: str = Field(min_length=1, max_length=4096, description="Message text. Supports WhatsApp formatting (*bold*, _italic_).")
    preview_url: bool = Field(default=False, description="Render a link preview for the first URL in the body.")

    def _content(self) -> Dict[str, Any]:
        return {"type": "text", "text": {"preview_url": self.preview_url, "body": self.body}}


class ImageMessage(_Message):
    """An image (JPEG/PNG, up to 5 MB) with an optional caption."""

    type: Literal["image"] = "image"
    id_or_url: IdOrUrl
    caption: Optional[str] = Field(default=None, max_length=1024)

    def _content(self) -> Dict[str, Any]:
        return {"type": "image", "image": media_object(self.id_or_url, caption=self.caption)}


class AudioMessage(_Message):
    """An audio file or voice note. Audio cannot have a caption."""

    type: Literal["audio"] = "audio"
    id_or_url: IdOrUrl

    def _content(self) -> Dict[str, Any]:
        return {"type": "audio", "audio": media_object(self.id_or_url)}


class VideoMessage(_Message):
    """A video (MP4/3GPP, up to 16 MB) with an optional caption."""

    type: Literal["video"] = "video"
    id_or_url: IdOrUrl
    caption: Optional[str] = Field(default=None, max_length=1024)

    def _content(self) -> Dict[str, Any]:
        return {"type": "video", "video": media_object(self.id_or_url, caption=self.caption)}


class DocumentMessage(_Message):
    """A file such as a PDF, invoice or spreadsheet (up to 100 MB)."""

    type: Literal["document"] = "document"
    id_or_url: IdOrUrl
    filename: Optional[str] = Field(default=None, max_length=240, description="File name shown to the user, with extension.")
    caption: Optional[str] = Field(default=None, max_length=1024)

    def _content(self) -> Dict[str, Any]:
        return {
            "type": "document",
            "document": media_object(self.id_or_url, filename=self.filename, caption=self.caption),
        }


class StickerMessage(_Message):
    """A sticker (WebP: static up to 100 KB, animated up to 500 KB)."""

    type: Literal["sticker"] = "sticker"
    id_or_url: IdOrUrl

    def _content(self) -> Dict[str, Any]:
        return {"type": "sticker", "sticker": media_object(self.id_or_url)}


class ReactionMessage(_Message):
    """React to a received message with an emoji. An empty emoji removes the reaction."""

    type: Literal["reaction"] = "reaction"
    message_id: str = Field(min_length=1, description="The wamid of the message to react to.")
    emoji: str = Field(max_length=10, description="A single emoji, or empty string to remove the reaction.")

    def _content(self) -> Dict[str, Any]:
        return {"type": "reaction", "reaction": {"message_id": self.message_id, "emoji": self.emoji}}

    def to_payload(self, to: str) -> Dict[str, Any]:
        payload = super().to_payload(to)
        payload.pop("context", None)  # reactions cannot quote-reply
        return payload


class LocationMessage(_Message):
    """A pin on the map, e.g. a store or meeting point."""

    type: Literal["location"] = "location"
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    name: Optional[str] = Field(default=None, max_length=1000)
    address: Optional[str] = Field(default=None, max_length=1000)

    def _content(self) -> Dict[str, Any]:
        loc: Dict[str, Any] = {"latitude": self.latitude, "longitude": self.longitude}
        if self.name:
            loc["name"] = self.name
        if self.address:
            loc["address"] = self.address
        return {"type": "location", "location": loc}


class ContactPhone(_Model):
    phone: str
    type: Optional[str] = Field(default=None, description="e.g. CELL, MAIN, WORK, HOME")
    wa_id: Optional[str] = Field(default=None, description="WhatsApp ID, enables the 'Message' button.")


class ContactEmail(_Model):
    email: str
    type: Optional[str] = Field(default=None, description="e.g. WORK, HOME")


class ContactCard(_Model):
    formatted_name: str = Field(min_length=1)
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    phones: List[ContactPhone] = Field(default_factory=list)
    emails: List[ContactEmail] = Field(default_factory=list)
    company: Optional[str] = None
    title: Optional[str] = None
    urls: List[str] = Field(default_factory=list)

    def to_api(self) -> Dict[str, Any]:
        name: Dict[str, Any] = {"formatted_name": self.formatted_name}
        if self.first_name:
            name["first_name"] = self.first_name
        if self.last_name:
            name["last_name"] = self.last_name
        if not self.first_name and not self.last_name:
            name["first_name"] = self.formatted_name  # API requires at least one name part
        card: Dict[str, Any] = {"name": name}
        if self.phones:
            card["phones"] = [p.model_dump(exclude_none=True) for p in self.phones]
        if self.emails:
            card["emails"] = [e.model_dump(exclude_none=True) for e in self.emails]
        if self.company or self.title:
            card["org"] = {k: v for k, v in {"company": self.company, "title": self.title}.items() if v}
        if self.urls:
            card["urls"] = [{"url": u} for u in self.urls]
        return card


class ContactsMessage(_Message):
    """One or more contact cards the user can save, e.g. a support agent's number."""

    type: Literal["contacts"] = "contacts"
    contacts: List[ContactCard] = Field(min_length=1)

    def _content(self) -> Dict[str, Any]:
        return {"type": "contacts", "contacts": [c.to_api() for c in self.contacts]}


# --------------------------------------------------------------------------- #
# templates
# --------------------------------------------------------------------------- #


class TemplateHeader(_Model):
    type: Literal["text", "image", "video", "document"] = Field(
        description="Must match the header format the template was approved with."
    )
    text: Optional[str] = Field(default=None, description="Value of the header variable, for text headers.")
    id_or_url: Optional[str] = Field(default=None, description="Media ID or URL, for media headers.")
    filename: Optional[str] = Field(default=None, description="For document headers.")

    @model_validator(mode="after")
    def _check(self) -> "TemplateHeader":
        if self.type == "text" and not self.text:
            raise ValueError("a text header needs 'text'")
        if self.type != "text" and not self.id_or_url:
            raise ValueError(f"an {self.type} header needs 'id_or_url'" if self.type == "image" else f"a {self.type} header needs 'id_or_url'")
        return self

    def to_component(self) -> Dict[str, Any]:
        if self.type == "text":
            param: Dict[str, Any] = {"type": "text", "text": self.text}
        else:
            extra = {"filename": self.filename} if self.type == "document" else {}
            param = {"type": self.type, self.type: media_object(self.id_or_url or "", **extra)}
        return {"type": "header", "parameters": [param]}


class TemplateButton(_Model):
    index: int = Field(ge=0, le=9, description="Zero-based position of the button in the template.")
    sub_type: Literal["url", "quick_reply", "copy_code"] = "url"
    value: str = Field(description="URL suffix variable, quick-reply payload, or coupon code.")

    def to_component(self) -> Dict[str, Any]:
        if self.sub_type == "quick_reply":
            param: Dict[str, Any] = {"type": "payload", "payload": self.value}
        elif self.sub_type == "copy_code":
            param = {"type": "coupon_code", "coupon_code": self.value}
        else:
            param = {"type": "text", "text": self.value}
        return {"type": "button", "sub_type": self.sub_type, "index": str(self.index), "parameters": [param]}


TemplateParams = Optional[Union[List[str], Dict[str, str]]]


def _body_component(params: TemplateParams) -> Optional[Dict[str, Any]]:
    if not params:
        return None
    if isinstance(params, dict):
        values = [{"type": "text", "parameter_name": k, "text": v} for k, v in params.items()]
    else:
        values = [{"type": "text", "text": v} for v in params]
    return {"type": "body", "parameters": values}


class TemplateCard(_Model):
    """One card of a carousel template. Cards are sent in the template's order."""

    header: TemplateHeader = Field(description="Every card needs its image or video: {type: image|video, id_or_url}.")
    body_params: TemplateParams = Field(default=None, description="Values for this card's body variables, if it has any.")
    buttons: Optional[List[TemplateButton]] = Field(default=None, description="Values for this card's buttons that need them.")

    @field_validator("header")
    @classmethod
    def _media_header(cls, v: TemplateHeader) -> TemplateHeader:
        if v.type not in ("image", "video"):
            raise ValueError("a carousel card header must be an image or a video")
        return v

    def to_api(self, index: int) -> Dict[str, Any]:
        comps: List[Dict[str, Any]] = [self.header.to_component()]
        body = _body_component(self.body_params)
        if body:
            comps.append(body)
        comps.extend(b.to_component() for b in self.buttons or [])
        return {"card_index": index, "components": comps}


class TemplateMessage(_Message):
    """A pre-approved template. The ONLY kind allowed outside the 24-hour customer service window
    (e.g. to start a conversation, send reminders or notifications). Templates may be billed."""

    type: Literal["template"] = "template"
    name: str = Field(min_length=1, description="Approved template name.")
    language: str = Field(default="en_US", description="Template language code, e.g. en_US, hi, pt_BR.")
    body_params: TemplateParams = Field(
        default=None,
        description="Values for body variables: a list for positional {{1}}, {{2}}..., or an object for named variables.",
    )
    header: Optional[TemplateHeader] = None
    buttons: Optional[List[TemplateButton]] = None
    cards: Optional[List[TemplateCard]] = Field(
        default=None,
        min_length=1,
        max_length=10,
        description="Carousel templates only: one entry per card, in the template's order. Each card needs a header image or video.",
    )
    components: Optional[List[Dict[str, Any]]] = Field(
        default=None,
        description="Advanced: raw Graph API template components, appended after the ones built from the fields above.",
    )

    def build_components(self) -> List[Dict[str, Any]]:
        comps: List[Dict[str, Any]] = []
        if self.header:
            comps.append(self.header.to_component())
        body = _body_component(self.body_params)
        if body:
            comps.append(body)
        for b in self.buttons or []:
            comps.append(b.to_component())
        if self.cards:
            comps.append({"type": "carousel", "cards": [c.to_api(i) for i, c in enumerate(self.cards)]})
        comps.extend(self.components or [])
        return comps

    def _content(self) -> Dict[str, Any]:
        template: Dict[str, Any] = {"name": self.name, "language": {"code": self.language}}
        comps = self.build_components()
        if comps:
            template["components"] = comps
        return {"type": "template", "template": template}


# --------------------------------------------------------------------------- #
# interactive
# --------------------------------------------------------------------------- #


class InteractiveHeader(_Model):
    type: Literal["text", "image", "video", "document"] = "text"
    text: Optional[str] = Field(default=None, max_length=60)
    id_or_url: Optional[str] = None
    filename: Optional[str] = None

    @model_validator(mode="before")
    @classmethod
    def _from_str(cls, data: Any) -> Any:
        if isinstance(data, str):
            return {"type": "text", "text": data}
        return data

    @model_validator(mode="after")
    def _check(self) -> "InteractiveHeader":
        if self.type == "text" and not self.text:
            raise ValueError("a text header needs 'text'")
        if self.type != "text" and not self.id_or_url:
            raise ValueError(f"an {self.type} header needs 'id_or_url'" if self.type == "image" else f"a {self.type} header needs 'id_or_url'")
        return self

    def to_api(self) -> Dict[str, Any]:
        if self.type == "text":
            return {"type": "text", "text": self.text}
        extra = {"filename": self.filename} if self.type == "document" else {}
        return {"type": self.type, self.type: media_object(self.id_or_url or "", **extra)}


HeaderField = Optional[InteractiveHeader]
_HEADER_DESC = "Optional header: {type: text, text} (max 60 chars) or {type: image|video|document, id_or_url}. A plain string is accepted as a text header."


def _interactive(kind: str, body: str, footer: Optional[str], header: Any, action: Dict[str, Any]) -> Dict[str, Any]:
    interactive: Dict[str, Any] = {"type": kind, "body": {"text": body}, "action": action}
    if header is not None:
        if isinstance(header, str):
            header = InteractiveHeader(type="text", text=header)
        interactive["header"] = header.to_api()
    if footer:
        interactive["footer"] = {"text": footer}
    return {"type": "interactive", "interactive": interactive}


class ReplyButton(_Model):
    id: str = Field(min_length=1, max_length=256, description="Returned to you in the webhook when tapped.")
    title: str = Field(min_length=1, max_length=20, description="Button label, max 20 characters.")


class ButtonsMessage(_Message):
    """Up to 3 tappable reply buttons. Best for yes/no, confirmations, or 2-3 quick choices.
    For 4-10 options use 'list'."""

    type: Literal["buttons"] = "buttons"
    body: str = Field(min_length=1, max_length=1024)
    buttons: List[ReplyButton] = Field(min_length=1, max_length=3)
    header: HeaderField = Field(default=None, description=_HEADER_DESC)
    footer: Optional[str] = Field(default=None, max_length=60)

    @field_validator("buttons")
    @classmethod
    def _unique(cls, v: List[ReplyButton]) -> List[ReplyButton]:
        ids = [b.id for b in v]
        if len(set(ids)) != len(ids):
            raise ValueError("button ids must be unique")
        titles = [b.title for b in v]
        if len(set(titles)) != len(titles):
            raise ValueError("button titles must be unique")
        return v

    def _content(self) -> Dict[str, Any]:
        action = {"buttons": [{"type": "reply", "reply": b.model_dump()} for b in self.buttons]}
        return _interactive("button", self.body, self.footer, self.header, action)


class ListRow(_Model):
    id: str = Field(min_length=1, max_length=200, description="Returned to you in the webhook when selected.")
    title: str = Field(min_length=1, max_length=24)
    description: Optional[str] = Field(default=None, max_length=72)


class ListSection(_Model):
    title: Optional[str] = Field(default=None, max_length=24, description="Required when there is more than one section.")
    rows: List[ListRow] = Field(min_length=1, max_length=10)


class ListMessage(_Message):
    """A menu the user opens to pick ONE option from up to 10 rows (optionally grouped in sections).
    Best for 4-10 choices such as products, time slots or categories."""

    type: Literal["list"] = "list"
    body: str = Field(min_length=1, max_length=4096)
    button_text: str = Field(min_length=1, max_length=20, description="Label of the button that opens the menu.")
    sections: List[ListSection] = Field(min_length=1, max_length=10)
    header: Optional[str] = Field(default=None, max_length=60, description="Optional text header.")
    footer: Optional[str] = Field(default=None, max_length=60)

    @model_validator(mode="after")
    def _check(self) -> "ListMessage":
        rows = [r for s in self.sections for r in s.rows]
        if len(rows) > 10:
            raise ValueError(f"a list can have at most 10 rows in total across all sections (got {len(rows)})")
        ids = [r.id for r in rows]
        if len(set(ids)) != len(ids):
            raise ValueError("row ids must be unique across all sections")
        if len(self.sections) > 1 and any(not s.title for s in self.sections):
            raise ValueError("every section needs a title when there is more than one section")
        return self

    def _content(self) -> Dict[str, Any]:
        sections = [s.model_dump(exclude_none=True) for s in self.sections]
        action = {"button": self.button_text, "sections": sections}
        return _interactive("list", self.body, self.footer, self.header, action)


class CtaUrlMessage(_Message):
    """A message with one button that opens a URL (payment link, tracking page, booking page)."""

    type: Literal["cta_url"] = "cta_url"
    body: str = Field(min_length=1, max_length=1024)
    display_text: str = Field(min_length=1, max_length=20, description="Button label, max 20 characters.")
    url: str = Field(min_length=1)
    header: HeaderField = Field(default=None, description=_HEADER_DESC)
    footer: Optional[str] = Field(default=None, max_length=60)

    @field_validator("url")
    @classmethod
    def _url(cls, v: str) -> str:
        if not is_url(v):
            raise ValueError("url must start with http:// or https://")
        return v

    def _content(self) -> Dict[str, Any]:
        action = {"name": "cta_url", "parameters": {"display_text": self.display_text, "url": self.url}}
        return _interactive("cta_url", self.body, self.footer, self.header, action)


class LocationRequestMessage(_Message):
    """Ask the user to share their location with one tap (delivery address, nearest store)."""

    type: Literal["location_request"] = "location_request"
    body: str = Field(min_length=1, max_length=1024)

    def _content(self) -> Dict[str, Any]:
        return {
            "type": "interactive",
            "interactive": {
                "type": "location_request_message",
                "body": {"text": self.body},
                "action": {"name": "send_location"},
            },
        }


class FlowMessage(_Message):
    """Open a WhatsApp Flow (a multi-screen form) for structured input like sign-up or booking."""

    type: Literal["flow"] = "flow"
    body: str = Field(min_length=1, max_length=1024)
    flow_cta: str = Field(min_length=1, max_length=30, description="Button label that opens the flow.")
    flow_id: Optional[str] = None
    flow_name: Optional[str] = None
    flow_token: Optional[str] = Field(default=None, description="Opaque token echoed back in the flow response.")
    flow_action: Literal["navigate", "data_exchange"] = "navigate"
    screen: Optional[str] = Field(default=None, description="First screen id, for flow_action=navigate.")
    data: Optional[Dict[str, Any]] = Field(default=None, description="Initial screen data, for flow_action=navigate.")
    mode: Literal["draft", "published"] = "published"
    header: HeaderField = Field(default=None, description=_HEADER_DESC)
    footer: Optional[str] = Field(default=None, max_length=60)

    @model_validator(mode="after")
    def _check(self) -> "FlowMessage":
        if bool(self.flow_id) == bool(self.flow_name):
            raise ValueError("give exactly one of flow_id or flow_name")
        return self

    def _content(self) -> Dict[str, Any]:
        params: Dict[str, Any] = {
            "flow_message_version": "3",
            "flow_cta": self.flow_cta,
            "flow_action": self.flow_action,
        }
        if self.flow_id:
            params["flow_id"] = self.flow_id
        else:
            params["flow_name"] = self.flow_name
        if self.flow_token:
            params["flow_token"] = self.flow_token
        if self.mode == "draft":
            params["mode"] = "draft"
        if self.flow_action == "navigate" and (self.screen or self.data):
            ap: Dict[str, Any] = {}
            if self.screen:
                ap["screen"] = self.screen
            if self.data:
                ap["data"] = self.data
            params["flow_action_payload"] = ap
        action = {"name": "flow", "parameters": params}
        return _interactive("flow", self.body, self.footer, self.header, action)


# --------------------------------------------------------------------------- #
# union + parsing
# --------------------------------------------------------------------------- #

MESSAGE_MODELS = (
    TextMessage,
    ButtonsMessage,
    ListMessage,
    CtaUrlMessage,
    TemplateMessage,
    ImageMessage,
    VideoMessage,
    AudioMessage,
    DocumentMessage,
    StickerMessage,
    LocationMessage,
    LocationRequestMessage,
    ContactsMessage,
    ReactionMessage,
    FlowMessage,
)

OutgoingMessage = Annotated[
    Union[
        TextMessage,
        ButtonsMessage,
        ListMessage,
        CtaUrlMessage,
        TemplateMessage,
        ImageMessage,
        VideoMessage,
        AudioMessage,
        DocumentMessage,
        StickerMessage,
        LocationMessage,
        LocationRequestMessage,
        ContactsMessage,
        ReactionMessage,
        FlowMessage,
    ],
    Field(discriminator="type"),
]

MESSAGE_TYPES = tuple(m.model_fields["type"].default for m in MESSAGE_MODELS)

_adapter: TypeAdapter = TypeAdapter(OutgoingMessage)


def _format_loc(loc: tuple) -> str:
    out = ""
    for part in loc:
        if isinstance(part, int):
            out += f"[{part}]"
        else:
            out += ("." if out else "") + str(part)
    return out or "message"


def format_validation_error(err: ValidationError, strip_tag: bool = True) -> str:
    """Turn a Pydantic ValidationError into short, LLM-fixable sentences."""
    lines = []
    for e in err.errors():
        loc = tuple(e.get("loc", ()))
        if strip_tag and loc and loc[0] in MESSAGE_TYPES:
            loc = loc[1:]
        # drop pydantic's internal union branch names
        loc = tuple(p for p in loc if p not in ("list[str]", "dict[str,str]"))
        where = _format_loc(loc)
        msg = e.get("msg", "invalid")
        if msg.startswith("Value error, "):
            msg = msg[len("Value error, "):]
        inp = e.get("input")
        if e.get("type") == "string_too_long" and isinstance(inp, str):
            msg += f" (got {len(inp)})"
        elif e.get("type") == "extra_forbidden":
            msg = "unknown field; remove it"
        lines.append(f"{where}: {msg}")
    # de-duplicate while keeping order
    seen = set()
    unique = [l for l in lines if not (l in seen or seen.add(l))]
    return "Invalid message: " + "; ".join(unique)


def parse_message(data: Union[Dict[str, Any], BaseModel]) -> Any:
    """Validate a dict (or model) into an OutgoingMessage, raising MessageValidationError."""
    if isinstance(data, MESSAGE_MODELS):
        return data
    try:
        return _adapter.validate_python(data)
    except ValidationError as err:
        raise MessageValidationError(format_validation_error(err), err.errors()) from None


def message_json_schema() -> Dict[str, Any]:
    """JSON Schema of the OutgoingMessage union."""
    return _adapter.json_schema()
