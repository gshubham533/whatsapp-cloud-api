"""WhatsApp Cloud API client for Python, designed to be driven by people and AI agents."""
from .conversation import ConversationStore, InMemoryStore
from .events import IncomingMessage, OtherEvent, StatusUpdate
from .exceptions import (
    MessageValidationError,
    WebhookSignatureError,
    WhatsAppAPIError,
    WhatsAppError,
    WindowClosedError,
)
from .messages import (
    AudioMessage,
    ButtonsMessage,
    ContactsMessage,
    CtaUrlMessage,
    DocumentMessage,
    FlowMessage,
    ImageMessage,
    ListMessage,
    LocationMessage,
    LocationRequestMessage,
    OutgoingMessage,
    ReactionMessage,
    StickerMessage,
    TemplateCard,
    TemplateMessage,
    TextMessage,
    VideoMessage,
    parse_message,
)
from .webhooks import incoming_messages, parse_webhook, require_signature, verify_signature, verify_subscription
from .whatsappcloudapi import DEFAULT_VERSION, WhatsApp

__version__ = "0.1.0"

__all__ = [
    "WhatsApp",
    "DEFAULT_VERSION",
    "__version__",
    # messages
    "OutgoingMessage",
    "parse_message",
    "TextMessage",
    "ButtonsMessage",
    "ListMessage",
    "CtaUrlMessage",
    "TemplateMessage",
    "TemplateCard",
    "ImageMessage",
    "VideoMessage",
    "AudioMessage",
    "DocumentMessage",
    "StickerMessage",
    "LocationMessage",
    "LocationRequestMessage",
    "ContactsMessage",
    "ReactionMessage",
    "FlowMessage",
    # webhooks
    "parse_webhook",
    "incoming_messages",
    "verify_subscription",
    "verify_signature",
    "require_signature",
    "IncomingMessage",
    "StatusUpdate",
    "OtherEvent",
    # conversation
    "ConversationStore",
    "InMemoryStore",
    # errors
    "WhatsAppError",
    "WhatsAppAPIError",
    "MessageValidationError",
    "WindowClosedError",
    "WebhookSignatureError",
]
