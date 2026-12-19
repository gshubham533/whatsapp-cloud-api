import base64
import json

import pytest
import responses
from conftest import BASE, PHONE_ID, webhook

from whatsapp_cloud_api import (
    IncomingMessage,
    OtherEvent,
    StatusUpdate,
    WebhookSignatureError,
    incoming_messages,
    parse_webhook,
    require_signature,
    verify_signature,
    verify_subscription,
)
from whatsapp_cloud_api.webhooks import compute_signature

CONTACTS = [{"profile": {"name": "Asha"}, "wa_id": "919"}]


def one(msg):
    events = parse_webhook(webhook(messages=[msg], contacts=CONTACTS))
    assert len(events) == 1 and isinstance(events[0], IncomingMessage)
    return events[0]


def test_verify_subscription():
    params = {"hub.mode": "subscribe", "hub.verify_token": "secret", "hub.challenge": "12345"}
    assert verify_subscription(params, "secret") == "12345"
    assert verify_subscription({**params, "hub.verify_token": "nope"}, "secret") is None
    assert verify_subscription({}, "secret") is None


def test_signature():
    raw = b'{"a":1}'
    sig = compute_signature(raw, "appsecret")
    assert verify_signature(raw, sig, "appsecret")
    assert not verify_signature(raw + b" ", sig, "appsecret")
    assert not verify_signature(raw, None, "appsecret")
    with pytest.raises(WebhookSignatureError):
        require_signature(raw, "sha256=bad", "appsecret")


def test_text_message():
    m = one({"from": "919", "id": "wamid.1", "timestamp": "1700000000", "type": "text", "text": {"body": "hi"}})
    assert m.from_ == "919" and m.text == "hi" and m.profile_name == "Asha"
    assert m.phone_number_id == PHONE_ID
    assert m.timestamp.year == 2023
    assert m.to_llm_text() == "hi"


def test_image_message():
    m = one({"from": "919", "id": "w", "timestamp": "1", "type": "image", "image": {"id": "IMG", "mime_type": "image/jpeg", "sha256": "x", "caption": "my receipt"}})
    assert m.media.id == "IMG" and m.media.caption == "my receipt"
    assert m.to_llm_text() == "[User sent image (image/jpeg, media_id=IMG)] Caption: my receipt"


def test_voice_note():
    m = one({"from": "919", "id": "w", "timestamp": "1", "type": "audio", "audio": {"id": "A", "mime_type": "audio/ogg; codecs=opus", "voice": True}})
    assert "voice note" in m.to_llm_text()


def test_button_reply_with_context():
    m = one({
        "from": "919", "id": "w", "timestamp": "1", "type": "interactive",
        "context": {"from": "1555", "id": "wamid.SENT"},
        "interactive": {"type": "button_reply", "button_reply": {"id": "yes", "title": "Yes"}},
    })
    assert m.reply_id == "yes"
    assert m.context.id == "wamid.SENT"
    assert m.to_llm_text() == '[Replying to message wamid.SENT] [User tapped button "Yes" (id=yes)]'


def test_list_reply():
    m = one({"from": "919", "id": "w", "timestamp": "1", "type": "interactive", "interactive": {"type": "list_reply", "list_reply": {"id": "slot9", "title": "9am", "description": "Monday"}}})
    assert m.reply_id == "slot9"
    assert m.to_llm_text() == '[User selected list option "9am" - Monday (id=slot9)]'


def test_flow_reply():
    m = one({"from": "919", "id": "w", "timestamp": "1", "type": "interactive", "interactive": {"type": "nfm_reply", "nfm_reply": {"name": "flow", "body": "Sent", "response_json": json.dumps({"email": "a@b.c", "flow_token": "t"})}}})
    assert m.interactive.response == {"email": "a@b.c", "flow_token": "t"}
    assert '"email": "a@b.c"' in m.to_llm_text()


def test_template_quick_reply_button():
    m = one({"from": "919", "id": "w", "timestamp": "1", "type": "button", "button": {"text": "Stop promotions", "payload": "STOP"}})
    assert m.reply_id == "STOP"
    assert "Stop promotions" in m.to_llm_text()


def test_location_reaction_contacts():
    m = one({"from": "919", "id": "w", "timestamp": "1", "type": "location", "location": {"latitude": 1.5, "longitude": 2.5, "name": "Home"}})
    assert m.to_llm_text() == "[User shared location Home: 1.5,2.5]"
    m = one({"from": "919", "id": "w", "timestamp": "1", "type": "reaction", "reaction": {"message_id": "wamid.S", "emoji": "❤️"}})
    assert "reacted ❤️" in m.to_llm_text()
    m = one({"from": "919", "id": "w", "timestamp": "1", "type": "contacts", "contacts": [{"name": {"formatted_name": "Ravi"}}]})
    assert "Ravi" in m.to_llm_text()


def test_unsupported_message_kept():
    m = one({"from": "919", "id": "w", "timestamp": "1", "type": "unsupported", "errors": [{"code": 131051, "title": "Message type unknown"}]})
    assert m.type == "unsupported" and m.errors[0].code == 131051
    assert "Unsupported" in m.to_llm_text()
    assert m.raw["type"] == "unsupported"


def test_status_update_with_error():
    events = parse_webhook(webhook(statuses=[{
        "id": "wamid.S", "status": "failed", "timestamp": "1700000000", "recipient_id": "919",
        "errors": [{"code": 131047, "title": "Re-engagement message", "error_data": {"details": "More than 24 hours have passed"}}],
    }]))
    s = events[0]
    assert isinstance(s, StatusUpdate) and s.failed
    assert s.errors[0].code == 131047 and "24 hours" in s.errors[0].details


def test_other_fields_and_garbage():
    events = parse_webhook(webhook(field="message_template_status_update", value_extra={"event": "APPROVED"}))
    assert isinstance(events[0], OtherEvent) and events[0].field == "message_template_status_update"
    assert parse_webhook({}) == []
    assert parse_webhook("nope") == []  # type: ignore[arg-type]


def test_incoming_messages_filter():
    payload = webhook(messages=[{"from": "919", "id": "w", "timestamp": "1", "type": "text", "text": {"body": "a"}}], statuses=[{"id": "s", "status": "read"}])
    assert len(parse_webhook(payload)) == 2
    assert len(incoming_messages(payload)) == 1


@responses.activate
def test_to_llm_content_with_image(client):
    responses.get(f"{BASE}/IMG", json={"url": "https://lookaside.fbsbx.com/img", "mime_type": "image/jpeg"})
    responses.get("https://lookaside.fbsbx.com/img", body=b"JPEGDATA")
    m = one({"from": "919", "id": "w", "timestamp": "1", "type": "image", "image": {"id": "IMG", "mime_type": "image/jpeg"}})
    blocks = m.to_llm_content(client, include_media=True)
    assert blocks[0]["type"] == "text"
    assert blocks[1] == {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(b"JPEGDATA").decode()}}
    oa = m.to_llm_content(client, include_media=True, format="openai")
    assert oa[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")


def test_to_llm_content_text_only_without_client():
    m = one({"from": "919", "id": "w", "timestamp": "1", "type": "image", "image": {"id": "IMG", "mime_type": "image/jpeg"}})
    assert len(m.to_llm_content(include_media=True)) == 1
