<div align="center">

# 💬 whatsapp-cloud-api

**The Python client for Meta's WhatsApp Cloud API, built for AI agents.**

Typed messages · Webhooks · Media · Templates · Ready-made LLM tools

[![PyPI version](https://img.shields.io/pypi/v/whatsapp-cloud-api?color=25D366&logo=pypi&logoColor=white)](https://pypi.org/project/whatsapp-cloud-api/)
[![Python versions](https://img.shields.io/pypi/pyversions/whatsapp-cloud-api?logo=python&logoColor=white)](https://pypi.org/project/whatsapp-cloud-api/)
[![Downloads](https://static.pepy.tech/badge/whatsapp-cloud-api/month)](https://pepy.tech/project/whatsapp-cloud-api)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/gshubham533/whatsapp-cloud-api/blob/main/LICENSE)
[![Typed](https://img.shields.io/badge/typing-typed-informational)](https://peps.python.org/pep-0561/)

[![GitHub stars](https://img.shields.io/github/stars/gshubham533/whatsapp-cloud-api?style=social)](https://github.com/gshubham533/whatsapp-cloud-api/stargazers)
[![GitHub forks](https://img.shields.io/github/forks/gshubham533/whatsapp-cloud-api?style=social)](https://github.com/gshubham533/whatsapp-cloud-api/network/members)
[![GitHub issues](https://img.shields.io/github/issues/gshubham533/whatsapp-cloud-api)](https://github.com/gshubham533/whatsapp-cloud-api/issues)
[![Last commit](https://img.shields.io/github/last-commit/gshubham533/whatsapp-cloud-api)](https://github.com/gshubham533/whatsapp-cloud-api/commits/main)

[Quick start](#-quick-start) ·
[Sending messages](#sending-messages) ·
[Webhooks](#receiving-messages-webhooks) ·
[AI agents](#using-with-ai-agents) ·
[Examples](#-examples) ·
[Contributing](#-contributing) ·
[Report a bug](https://github.com/gshubham533/whatsapp-cloud-api/issues/new)

</div>

---

## ✨ Why whatsapp-cloud-api?

| Feature | What you get |
|---|---|
| 📨 **Every message type** | Text, media, location, contacts, reactions, templates (incl. carousels), reply buttons, lists, link buttons, location requests and Flows |
| ✅ **Validated before sending** | WhatsApp's limits (button titles, list sizes, text length) are checked locally, with readable errors |
| 🪝 **Webhooks made easy** | Subscription handshake, signature checks, and parsing into typed events, with no framework lock-in |
| 🖼️ **Media** | Upload, download and delete, from files or bytes |
| 🏢 **Business management** | Templates, business profile, phone numbers |
| 🤖 **AI-agent ready** | One tool schema for Claude/OpenAI, model-fixable errors, 24-hour-window enforcement, and incoming messages as LLM content |

<details>
<summary><b>📚 Table of contents</b></summary>

- [Installation](#-installation)
- [Quick start](#-quick-start)
  - [Error handling](#error-handling)
- [Sending messages](#sending-messages)
  - [One method for every type: `send()`](#one-method-for-every-type-send)
  - [Convenience methods](#convenience-methods)
  - [Templates](#templates)
- [Receiving messages (webhooks)](#receiving-messages-webhooks)
- [Media](#media)
- [Business management](#business-management)
- [Using with AI agents](#using-with-ai-agents)
- [Examples](#-examples)
- [Development](#-development)
- [Contributing](#-contributing)
- [Contributors](#-contributors)
- [Star history](#-star-history)
- [License](#-license)

</details>

## 📦 Installation

```bash
pip install whatsapp-cloud-api
```

Requires Python 3.9+.

## 🚀 Quick start

```python
from whatsapp_cloud_api import WhatsApp

wa = WhatsApp(
    "your_phone_number_id",
    "your_access_token",
    business_account_id="your_waba_id",  # optional; needed for template management
)

wa.send_text_message("919876543210", "Hello from Python!")
```

Existing code keeps working. `from whatsapp_cloud_api.whatsappcloudapi import WhatsApp` and all `send_*` methods from 0.0.x keep their signatures and still return a `requests.Response`.

### Error handling

By default, failed requests return the `requests.Response` so that you can inspect it. Pass `raise_on_error=True` to get exceptions instead:

```python
from whatsapp_cloud_api import WhatsApp, WhatsAppAPIError

wa = WhatsApp(PHONE_ID, TOKEN, raise_on_error=True)
try:
    wa.send_text_message(to, "hi")
except WhatsAppAPIError as e:
    print(e.code, e.subcode, e.message, e.fbtrace_id)
```

Methods that return data rather than a response (for example `list_templates` and `download_media`) always raise `WhatsAppAPIError` on failure. Messages are validated before sending: an invalid message raises `MessageValidationError` with a readable explanation.

## Sending messages

### One method for every type: `send()`

`send()` accepts a message model or a plain dict with a `type` field:

```python
wa.send(to, {"type": "text", "body": "Hi!"})

wa.send(to, {
    "type": "buttons",
    "body": "Confirm your order?",
    "buttons": [{"id": "yes", "title": "Yes"}, {"id": "no", "title": "No"}],
})

from whatsapp_cloud_api import ListMessage
wa.send(to, ListMessage(
    body="Pick a delivery slot",
    button_text="Slots",
    sections=[{"title": "Tomorrow", "rows": [{"id": "am", "title": "Morning"}, {"id": "pm", "title": "Evening"}]}],
))
```

| `type` | Use it for |
|---|---|
| `text` | Normal replies (max 4096 chars) |
| `buttons` | 2–3 quick choices; titles up to 20 chars |
| `list` | 4–10 options in a menu |
| `cta_url` | A button that opens a link |
| `location_request` | Asking the user to share their location |
| `template` | Approved templates; the only type allowed outside the 24-hour window |
| `image`, `video`, `audio`, `document`, `sticker` | Media, given as a media id or a public `https://` URL |
| `location`, `contacts`, `reaction`, `flow` | A map pin, contact cards, an emoji reaction, a WhatsApp Flow form |

WhatsApp's limits are enforced before any request is made:

```python
>>> wa.send(to, {"type": "buttons", "body": "x", "buttons": [{"id": "a", "title": "Yes, confirm my order now"}]})
MessageValidationError: Invalid message: buttons[0].title: String should have at most 20 characters (got 25)
```

### Convenience methods

```python
wa.send_text_message(to, "Hello", preview_url=False, reply_to_message_id=None)
wa.send_image_message(to, "https://example.com/a.jpg", caption="Our menu")
wa.send_video_message(to, media_id, caption="Demo")
wa.send_audio_message(to, media_id)
wa.send_document_message(to, media_id, filename="invoice.pdf", caption="Your invoice")
wa.send_sticker_message(to, media_id)
wa.send_media_message(to, "image", media_id_or_url, caption="...")
wa.send_react_to_message(to, message_id, "👍")

wa.send_reply_buttons(to, "Confirm?", [("yes", "Yes"), ("no", "No")], footer="Reply below")
wa.send_list_message(to, "Choose a product", "Products", [{"title": "Tea", "rows": [{"id": "g", "title": "Green"}]}])
wa.send_cta_url(to, "Track your parcel", "Track", "https://track.example/123")
wa.send_location_request(to, "Where should we deliver?")
wa.send_location(to, 19.076, 72.877, name="Our store", address="Mumbai")
wa.send_contacts(to, [{"formatted_name": "Support", "phones": [{"phone": "+15551234567", "type": "WORK"}]}])
wa.send_flow_message(to, "Sign up in 30 seconds", "Start", flow_id="1234", flow_token="abc")

wa.mark_as_read(incoming_message_id, typing_indicator=True)
```

### Templates

```python
wa.send_template_message(to, "hello_world")  # no variables

wa.send_template_message(
    to, "order_update", "en_US",
    header={"type": "image", "id_or_url": "https://example.com/parcel.jpg"},
    body_params=["Asha", "#1042"],  # {{1}}, {{2}}; use a dict for named variables
    buttons=[{"index": 0, "sub_type": "url", "value": "1042"}],
)
```

Carousel templates take one entry per card, in the template's order:

```python
wa.send_template_message(
    to, "summer_recipes",
    cards=[
        {"header": {"type": "image", "id_or_url": "https://example.com/1.jpg"}},
        {"header": {"type": "image", "id_or_url": "https://example.com/2.jpg"}, "body_params": ["20% off"]},
    ],
)
```

Raw Graph API `components` can still be passed as the fourth argument.

## Receiving messages (webhooks)

The helpers are framework-agnostic and use only the standard library:

```python
from whatsapp_cloud_api import parse_webhook, verify_signature, verify_subscription, IncomingMessage, StatusUpdate

# GET /webhook: Meta's verification handshake
challenge = verify_subscription(request.args, VERIFY_TOKEN)  # str to echo back with 200, or None -> 403

# POST /webhook
if not verify_signature(raw_body, request.headers["X-Hub-Signature-256"], APP_SECRET):
    abort(401)

for event in parse_webhook(payload):
    if isinstance(event, IncomingMessage):
        event.from_, event.profile_name, event.type, event.text
        event.reply_id     # id of the button or list row the user tapped
        event.media        # .id, .mime_type, .caption, ... for media messages
        event.to_llm_text()  # e.g. '[User tapped button "Yes" (id=yes)]'
    elif isinstance(event, StatusUpdate):
        event.status, event.errors   # sent / delivered / read / failed
```

Unknown message types and webhook fields are never dropped. They come through with `type` and `raw` (or as an `OtherEvent`). See [examples/flask_webhook.py](examples/flask_webhook.py) and [examples/fastapi_webhook.py](examples/fastapi_webhook.py).

## Media

```python
media_id = wa.upload_media_file("menu.pdf")           # MIME type guessed from the extension
media_id = wa.upload_media("a.png", data, "image/png")  # from bytes (returns None on failure)
info     = wa.get_media_info(media_id)                # url, mime_type, sha256, file_size
data     = wa.download_media(media_id)                # bytes
path     = wa.download_media_to(media_id, "downloads/")  # directory or full file path
wa.delete_media(media_id)
```

## Business management

These methods need `business_account_id`:

```python
wa.list_templates(status="APPROVED")
wa.create_template("order_update", "UTILITY", "en_US", components=[{"type": "BODY", "text": "Hi {{1}}, order {{2}} shipped."}])
wa.delete_template("order_update")
handle = wa.upload_template_media("image/png", png_bytes)  # sample for a media header

wa.get_business_profile()
wa.update_business_profile(about="Fresh tea, delivered", websites=["https://example.com"])
wa.list_phone_numbers()
wa.get_phone_number()
```

## Using with AI agents

The library does not call an LLM itself. It gives your agent what it needs to use WhatsApp well:

1. **One tool with a complete schema.** `wa.as_tools()` returns a `send_whatsapp_message` tool. Its input is a union of every message type, with WhatsApp's limits written into the schema and guidance on which type to pick. If `business_account_id` is set, it also lists your approved templates with their variables.
2. **Errors the model can fix.** `wa.handle_tool_call(name, input)` never raises for expected failures. It returns `{"ok": False, "error": "buttons[0].title: ... (got 25)"}`, so the model can correct its input and retry.
3. **The 24-hour rule.** A successful send response only means Meta *accepted* the message. A free-form message sent outside the user's 24-hour window is accepted and then silently dropped; the failure only shows up later as a `failed` status on the webhook (error 131047). For agents, use `enforce_window=True, unknown_window="block"`, so the library refuses those sends up front and tells the model to use a template instead.

   Call `wa.record_inbound(payload)` on every webhook to track each user's window. With `enforce_window=True`, a free-form message to a user whose window has closed is refused with a hint to use a template. A `get_conversation_window` tool is added automatically when a conversation store is configured.
4. **Incoming messages as LLM input.** `msg.to_llm_content(wa, include_media=True)` returns content blocks: text, readable descriptions of button and list taps, and images downloaded as base64 image blocks. Use `format="openai"` for OpenAI-style blocks.

```python
import anthropic
from whatsapp_cloud_api import WhatsApp, InMemoryStore

wa = WhatsApp(PHONE_ID, TOKEN, business_account_id=WABA_ID,
              conversation_store=InMemoryStore(), enforce_window=True)
tools = wa.as_tools(format="anthropic")   # or format="openai"

response = anthropic.Anthropic().messages.create(
    model="claude-opus-5-5", max_tokens=16000, tools=tools,
    system="Reply to the user only by calling send_whatsapp_message.",
    messages=[{"role": "user", "content": incoming.to_llm_content(wa, include_media=True)}],
)
for block in response.content:
    if block.type == "tool_use":
        result = wa.handle_tool_call(block.name, block.input)  # {"ok": True, "message_id": ...}
```

[examples/claude_agent_loop.py](examples/claude_agent_loop.py) shows a complete agent loop: webhook in, Claude decides, tool results go back to Claude.

`InMemoryStore` is process-local. For production, implement `get_last_inbound(wa_id)` and `set_last_inbound(wa_id, ts)` on top of Redis or your database.

## 🧩 Examples

| Example | What it shows |
|---|---|
| [claude_agent_loop.py](https://github.com/gshubham533/whatsapp-cloud-api/blob/main/examples/claude_agent_loop.py) | A full AI agent: webhook in, Claude picks the message type, tool results go back to Claude |
| [fastapi_webhook.py](https://github.com/gshubham533/whatsapp-cloud-api/blob/main/examples/fastapi_webhook.py) | Webhook verification and message handling with FastAPI |
| [flask_webhook.py](https://github.com/gshubham533/whatsapp-cloud-api/blob/main/examples/flask_webhook.py) | The same webhook with Flask |

## 🛠️ Development

```bash
git clone https://github.com/gshubham533/whatsapp-cloud-api.git
cd whatsapp-cloud-api
pip install -e ".[dev]"
pytest
```

## 🤝 Contributing

Contributions are welcome: bug reports, features, docs and examples. Read the [contributing guide](https://github.com/gshubham533/whatsapp-cloud-api/blob/main/CONTRIBUTING.md) to get started, or pick up a [good first issue](https://github.com/gshubham533/whatsapp-cloud-api/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22).

## 👥 Contributors

<a href="https://github.com/gshubham533/whatsapp-cloud-api/graphs/contributors">
  <img src="https://contrib.rocks/image?repo=gshubham533/whatsapp-cloud-api" alt="Contributors" />
</a>

## 📈 Star history

<a href="https://star-history.com/#gshubham533/whatsapp-cloud-api&Date">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=gshubham533/whatsapp-cloud-api&type=Date&theme=dark" />
    <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/svg?repos=gshubham533/whatsapp-cloud-api&type=Date" />
    <img alt="Star history chart" src="https://api.star-history.com/svg?repos=gshubham533/whatsapp-cloud-api&type=Date" />
  </picture>
</a>

<div align="center">

**If this project saves you time, please give it a ⭐ on [GitHub](https://github.com/gshubham533/whatsapp-cloud-api). It helps others find it.**

</div>

## 📄 License

Released under the [MIT License](https://github.com/gshubham533/whatsapp-cloud-api/blob/main/LICENSE).

## Disclaimer

This module is not officially affiliated with WhatsApp or Meta. It is an independent project developed by @gshubham533 @YesYouWhyOhJee @Shlok221B @Shashanksingh8208.
