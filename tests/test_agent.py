import json
from datetime import datetime, timedelta, timezone

import pytest
import responses
from conftest import BASE, MESSAGES_URL, PHONE_ID, TOKEN, WABA_ID, graph_error, now_ts, sent_ok, webhook

from whatsapp_cloud_api import InMemoryStore, WhatsApp, WindowClosedError
from whatsapp_cloud_api.agent import SEND_TOOL, WINDOW_TOOL, summarize_template
from whatsapp_cloud_api.conversation import window_status

TEMPLATES = {
    "data": [
        {
            "name": "order_update", "language": "en_US", "category": "UTILITY", "status": "APPROVED", "id": "T1",
            "components": [
                {"type": "HEADER", "format": "IMAGE"},
                {"type": "BODY", "text": "Hi {{1}}, order {{2}} has shipped."},
                {"type": "BUTTONS", "buttons": [{"type": "URL", "text": "Track", "url": "https://t.example/{{1}}"}, {"type": "QUICK_REPLY", "text": "Thanks"}]},
            ],
        },
        {
            "name": "welcome", "language": "hi", "category": "MARKETING", "status": "APPROVED", "id": "T2",
            "parameter_format": "NAMED",
            "components": [{"type": "BODY", "text": "Namaste {{first_name}}!"}],
        },
        {
            "name": "recipes_carousel", "language": "en_US", "category": "MARKETING", "status": "APPROVED", "id": "T3",
            "components": [
                {"type": "BODY", "text": "Fresh summer recipes."},
                {"type": "CAROUSEL", "cards": [
                    {"components": [{"type": "HEADER", "format": "IMAGE"}, {"type": "BODY", "text": "Sheet pan dinner"}, {"type": "BUTTONS", "buttons": [{"type": "URL", "text": "Get recipe", "url": "https://r.example/a"}]}]},
                    {"components": [{"type": "HEADER", "format": "IMAGE"}, {"type": "BODY", "text": "Salad {{1}}"}, {"type": "BUTTONS", "buttons": [{"type": "URL", "text": "Get recipe", "url": "https://r.example/{{1}}"}]}]},
                ]},
            ],
        },
    ]
}


def _walk(node):
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v)


def test_summarize_carousel_template():
    s = summarize_template(TEMPLATES["data"][2])
    cards = s["carousel_cards"]
    assert len(cards) == 2 and cards[0]["header"] == "IMAGE"
    assert cards[1]["body_variables"] == ["1"] and cards[1]["buttons"][0]["needs_value"] is True
    assert cards[0]["buttons"][0]["needs_value"] is False


def test_summarize_template():
    s = summarize_template(TEMPLATES["data"][0])
    assert s["header"] == {"format": "IMAGE", "variables": []}
    assert s["body_variables"] == ["1", "2"]
    assert s["buttons"][0]["needs_value"] is True and s["buttons"][1]["needs_value"] is False


@responses.activate
def test_as_tools_anthropic_schema_is_self_contained_and_has_limits():
    responses.get(f"{BASE}/{WABA_ID}/message_templates", json=TEMPLATES)
    wa = WhatsApp(PHONE_ID, TOKEN, business_account_id=WABA_ID)
    tools = wa.as_tools()
    assert len(tools) == 1
    tool = tools[0]
    assert tool["name"] == SEND_TOOL
    schema = tool["input_schema"]
    text = json.dumps(schema)
    assert "$ref" not in text and "$defs" not in text and '"discriminator"' not in text and "oneOf" not in text
    variants = schema["properties"]["message"]["anyOf"]
    types = {v["properties"]["type"]["const"] for v in variants}
    assert {"text", "buttons", "list", "template", "cta_url", "location_request"} <= types
    buttons = next(v for v in variants if v["properties"]["type"]["const"] == "buttons")
    assert buttons["properties"]["buttons"]["maxItems"] == 3
    assert buttons["properties"]["buttons"]["items"]["properties"]["title"]["maxLength"] == 20
    # guidance + template catalog in description
    assert "24-hour" in tool["description"]
    assert "order_update (en_US, UTILITY)" in tool["description"]
    assert "body_params named: first_name" in tool["description"]
    assert "carousel of 2 cards: pass 'cards' with exactly 2 entries" in tool["description"]
    assert "card 1: body_params 1; buttons #0 url" in tool["description"]


def test_as_tools_openai_format_and_window_tool():
    wa = WhatsApp(PHONE_ID, TOKEN, conversation_store=InMemoryStore())
    tools = wa.as_tools(format="openai")
    assert [t["function"]["name"] for t in tools] == [SEND_TOOL, WINDOW_TOOL]
    assert tools[0]["type"] == "function"
    assert tools[0]["function"]["parameters"]["required"] == ["to", "message"]


@responses.activate
def test_as_tools_survives_catalog_failure():
    responses.get(f"{BASE}/{WABA_ID}/message_templates", json=graph_error(), status=500)
    wa = WhatsApp(PHONE_ID, TOKEN, business_account_id=WABA_ID)
    assert wa.as_tools()[0]["name"] == SEND_TOOL


def test_schemas_validate_as_json_schema():
    jsonschema = pytest.importorskip("jsonschema")
    wa = WhatsApp(PHONE_ID, TOKEN)
    schema = wa.as_tools(include_templates=False)[0]["input_schema"]
    jsonschema.Draft202012Validator.check_schema(schema)
    jsonschema.validate({"to": "919", "message": {"type": "text", "body": "hi"}}, schema)


# ------------------------------------------------------------------ handle_tool_call


@responses.activate
def test_handle_tool_call_success(client):
    responses.post(MESSAGES_URL, json=sent_ok("wamid.NEW"))
    r = client.handle_tool_call(SEND_TOOL, {"to": "919", "message": {"type": "buttons", "body": "Ok?", "buttons": [{"id": "y", "title": "Yes"}]}})
    assert r == {"ok": True, "type": "buttons", "message_id": "wamid.NEW"}


def test_handle_tool_call_validation_error_is_fixable(client):
    r = client.handle_tool_call(SEND_TOOL, {"to": "919", "message": {"type": "buttons", "body": "Ok?", "buttons": [{"id": "y", "title": "Yes please confirm my order"}]}})
    assert r["ok"] is False and r["error_type"] == "validation"
    assert "buttons[0].title" in r["error"] and "at most 20" in r["error"]


def test_handle_tool_call_accepts_json_strings(client):
    r = client.handle_tool_call(SEND_TOOL, json.dumps({"to": "919", "message": json.dumps({"type": "nope"})}))
    assert r["ok"] is False and "nope" in r["error"]


def test_handle_tool_call_bad_inputs(client):
    assert client.handle_tool_call(SEND_TOOL, {"message": {}})["ok"] is False
    assert client.handle_tool_call(SEND_TOOL, {"to": "919"})["ok"] is False
    assert client.handle_tool_call("other_tool", {"to": "919"})["error"] == "unknown tool 'other_tool'"


@responses.activate
def test_handle_tool_call_api_error(client):
    responses.post(MESSAGES_URL, json=graph_error("Re-engagement message", code=131047), status=400)
    r = client.handle_tool_call(SEND_TOOL, {"to": "919", "message": {"type": "text", "body": "hi"}})
    assert r["ok"] is False and r["error_type"] == "api" and r["code"] == 131047


# ------------------------------------------------------------------ window


def test_window_status():
    now = datetime(2026, 1, 2, 12, tzinfo=timezone.utc)
    assert window_status(None, now)["open"] is None
    assert window_status(now - timedelta(hours=23), now)["open"] is True
    assert window_status(now - timedelta(hours=25), now)["open"] is False


def test_record_inbound_from_webhook_creates_store():
    wa = WhatsApp(PHONE_ID, TOKEN)
    payload = webhook(messages=[{"from": "919876", "id": "w", "timestamp": now_ts(), "type": "text", "text": {"body": "hi"}}])
    assert wa.record_inbound(payload) == 1
    assert isinstance(wa.conversation_store, InMemoryStore)
    assert wa.conversation_window("+91 9876")["open"] is True


@responses.activate
def test_enforce_window_blocks_free_form_but_allows_templates():
    responses.get(f"{BASE}/{WABA_ID}/message_templates", json=TEMPLATES)
    responses.post(MESSAGES_URL, json=sent_ok())
    store = InMemoryStore()
    store.set_last_inbound("919", datetime.now(timezone.utc) - timedelta(hours=30))
    wa = WhatsApp(PHONE_ID, TOKEN, business_account_id=WABA_ID, conversation_store=store, enforce_window=True)
    with pytest.raises(WindowClosedError) as exc:
        wa.send("919", {"type": "text", "body": "hi"})
    assert "order_update (en_US)" in str(exc.value)
    wa.send("919", {"type": "template", "name": "welcome", "language": "hi", "body_params": {"first_name": "Asha"}})
    assert len([c for c in responses.calls if c.request.method == "POST"]) == 1
    r = wa.handle_tool_call(SEND_TOOL, {"to": "919", "message": {"type": "text", "body": "hi"}})
    assert r["error_type"] == "window_closed" and "template" in r["error"]


@responses.activate
def test_unknown_window_allow_vs_block():
    responses.post(MESSAGES_URL, json=sent_ok())
    allow = WhatsApp(PHONE_ID, TOKEN, conversation_store=InMemoryStore(), enforce_window=True)
    allow.send("919", {"type": "text", "body": "hi"})
    block = WhatsApp(PHONE_ID, TOKEN, conversation_store=InMemoryStore(), enforce_window=True, unknown_window="block")
    with pytest.raises(WindowClosedError, match="not known to be open"):
        block.send("919", {"type": "text", "body": "hi"})


def test_window_tool(client):
    client.record_inbound(webhook(messages=[{"from": "919", "id": "w", "timestamp": now_ts(), "type": "text", "text": {"body": "x"}}]))
    r = client.handle_tool_call(WINDOW_TOOL, {"to": "919"})
    assert r["ok"] is True and r["open"] is True
