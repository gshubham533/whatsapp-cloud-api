# Changelog

## 0.1.0

### Added
- `WhatsApp.send(to, message)` for every message type, using typed Pydantic models (`TextMessage`, `ButtonsMessage`, `ListMessage`, `TemplateMessage`, ...) or plain dicts. WhatsApp's limits are checked before sending and reported in readable `MessageValidationError`s.
- New message types: templates (positional and named variables, media headers, button parameters), reply buttons, lists, CTA URL buttons, location requests, Flows, locations, contacts and stickers. Also `mark_as_read` with an optional typing indicator.
- Webhooks: `verify_subscription`, `verify_signature` / `require_signature`, and `parse_webhook`, which returns typed `IncomingMessage`, `StatusUpdate` and `OtherEvent` objects.
- Media: `upload_media_file`, `get_media_info`, `download_media`, `download_media_to` and `delete_media`.
- Business management: `list_templates`, `get_template`, `create_template`, `delete_template`, `upload_template_media`, `get_business_profile`, `update_business_profile`, `list_phone_numbers` and `get_phone_number`.
- AI agent support: `as_tools()` (Anthropic and OpenAI formats), `handle_tool_call()`, `template_catalog()`, `IncomingMessage.to_llm_content()`, and 24-hour window tracking (`record_inbound`, `conversation_window`, `enforce_window`, and pluggable `ConversationStore`).
- Carousel templates: `TemplateMessage.cards` / `send_template_message(cards=...)`, and carousel cards described in the template catalog for agents.
- Typed exceptions (`WhatsAppAPIError`, `MessageValidationError`, `WindowClosedError`, `WebhookSignatureError`), an opt-in `raise_on_error=True`, a shared `requests.Session`, and request timeouts.
- Test suite and examples (Flask, FastAPI, Claude agent loop).

### Fixed
- `send_document_message` passed the caption as the filename and the reply id as the caption.
- `send_media_message` raised a `KeyError` when given a caption for anything other than a document, and ignored `file_name`.
- Media id/URL detection no longer treats any string containing "https" as a URL.
- `get_media_url` crashed when `media/<type>/` did not exist, and built bad file extensions from MIME types with parameters (for example `audio/ogg; codecs=opus`).
- `requests` is now declared as a dependency.

### Changed
- The default Graph API version is now `v26.0` (it was `v15.0`). Pass `version=` to pin a different one.
- Requires Python 3.9+ and adds `pydantic>=2.5` as a dependency.
- Removed the unused `WhatsappCloudAPI/` package and the committed build artifacts in `dist/`.
