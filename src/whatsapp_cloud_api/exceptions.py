"""Exceptions raised by whatsapp-cloud-api."""
from typing import Any, Optional


class WhatsAppError(Exception):
    """Base class for every error raised by this library."""


class WhatsAppAPIError(WhatsAppError):
    """The Graph API returned an error response.

    Only raised when the client was created with ``raise_on_error=True``
    (or by methods that return parsed data instead of a raw response).
    """

    def __init__(
        self,
        message: str,
        *,
        code: Optional[int] = None,
        subcode: Optional[int] = None,
        error_type: Optional[str] = None,
        fbtrace_id: Optional[str] = None,
        details: Optional[str] = None,
        status_code: Optional[int] = None,
        response: Any = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.subcode = subcode
        self.error_type = error_type
        self.fbtrace_id = fbtrace_id
        self.details = details
        self.status_code = status_code
        self.response = response

    def __str__(self) -> str:
        parts = [self.message]
        if self.details:
            parts.append(f"({self.details})")
        if self.code is not None:
            parts.append(f"[code={self.code}" + (f", subcode={self.subcode}" if self.subcode else "") + "]")
        return " ".join(parts)


class MessageValidationError(WhatsAppError, ValueError):
    """An outgoing message failed validation before it was sent.

    ``str(err)`` is written to be readable by both people and LLMs, so an
    agent can fix its input and retry.
    """

    def __init__(self, message: str, errors: Optional[list] = None) -> None:
        super().__init__(message)
        self.errors = errors or []


class WindowClosedError(WhatsAppError):
    """A free-form message was sent outside the 24-hour customer service window.

    Outside the window WhatsApp only accepts approved template messages.
    """

    def __init__(self, message: str, to: Optional[str] = None, templates: Optional[list] = None) -> None:
        super().__init__(message)
        self.to = to
        self.templates = templates or []


class WebhookSignatureError(WhatsAppError):
    """A webhook request's X-Hub-Signature-256 header did not match its body."""
