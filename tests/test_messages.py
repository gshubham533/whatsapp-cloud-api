import pytest

from whatsapp_cloud_api import MessageValidationError, parse_message
from whatsapp_cloud_api.messages import (
    ButtonsMessage,
    DocumentMessage,
    ImageMessage,
    TemplateMessage,
    TextMessage,
)
from whatsapp_cloud_api.whatsappcloudapi import _MessageData

TO = "919876543210"


def payload(data):
    return parse_message(data).to_payload(TO)


def test_text_payload():
    p = payload({"type": "text", "body": "hi", "reply_to_message_id": "wamid.X"})
    assert p == {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": TO,
        "type": "text",
        "text": {"preview_url": False, "body": "hi"},
        "context": {"message_id": "wamid.X"},
    }


@pytest.mark.parametrize(
    "value,key",
    [("https://x.com/a.jpg", "link"), ("http://x.com/a.jpg", "link"), ("123456", "id"), ("my-https-id", "id")],
)
def test_media_id_vs_link(value, key):
    p = payload({"type": "image", "id_or_url": value, "caption": "c"})
    assert p["image"] == {key: value, "caption": "c"}


def test_document_filename_and_caption():
    p = payload({"type": "document", "id_or_url": "99", "filename": "inv.pdf", "caption": "Your invoice"})
    assert p["document"] == {"id": "99", "filename": "inv.pdf", "caption": "Your invoice"}


def test_audio_and_sticker():
    assert payload({"type": "audio", "id_or_url": "1"})["audio"] == {"id": "1"}
    assert payload({"type": "sticker", "id_or_url": "2"})["sticker"] == {"id": "2"}


def test_reaction_never_has_context():
    p = payload({"type": "reaction", "message_id": "wamid.A", "emoji": "👍", "reply_to_message_id": "wamid.B"})
    assert p["reaction"] == {"message_id": "wamid.A", "emoji": "👍"}
    assert "context" not in p


def test_location_and_contacts():
    p = payload({"type": "location", "latitude": 19.07, "longitude": 72.87, "name": "Office"})
    assert p["location"] == {"latitude": 19.07, "longitude": 72.87, "name": "Office"}
    p = payload({"type": "contacts", "contacts": [{"formatted_name": "Support", "phones": [{"phone": "+1555", "type": "WORK"}], "company": "Acme"}]})
    assert p["contacts"] == [
        {"name": {"formatted_name": "Support", "first_name": "Support"}, "phones": [{"phone": "+1555", "type": "WORK"}], "org": {"company": "Acme"}}
    ]


def test_buttons_payload_with_text_header_shortcut():
    p = payload({"type": "buttons", "body": "Confirm?", "buttons": [{"id": "y", "title": "Yes"}, {"id": "n", "title": "No"}], "header": "Order #1", "footer": "Reply below"})
    assert p["type"] == "interactive"
    i = p["interactive"]
    assert i["type"] == "button"
    assert i["header"] == {"type": "text", "text": "Order #1"}
    assert i["footer"] == {"text": "Reply below"}
    assert i["action"]["buttons"][0] == {"type": "reply", "reply": {"id": "y", "title": "Yes"}}


def test_buttons_media_header():
    p = payload({"type": "buttons", "body": "b", "buttons": [{"id": "a", "title": "A"}], "header": {"type": "image", "id_or_url": "https://x/y.png"}})
    assert p["interactive"]["header"] == {"type": "image", "image": {"link": "https://x/y.png"}}


def test_list_payload():
    p = payload({
        "type": "list", "body": "Pick a slot", "button_text": "Slots",
        "sections": [{"title": "Mon", "rows": [{"id": "m9", "title": "9am"}]}, {"title": "Tue", "rows": [{"id": "t9", "title": "9am", "description": "Morning"}]}],
    })
    i = p["interactive"]
    assert i["type"] == "list"
    assert i["action"]["button"] == "Slots"
    assert i["action"]["sections"][1]["rows"][0] == {"id": "t9", "title": "9am", "description": "Morning"}


def test_cta_url_and_location_request():
    p = payload({"type": "cta_url", "body": "Pay now", "display_text": "Pay", "url": "https://pay.example/1"})
    assert p["interactive"]["action"] == {"name": "cta_url", "parameters": {"display_text": "Pay", "url": "https://pay.example/1"}}
    p = payload({"type": "location_request", "body": "Where should we deliver?"})
    assert p["interactive"] == {"type": "location_request_message", "body": {"text": "Where should we deliver?"}, "action": {"name": "send_location"}}


def test_flow_payload():
    p = payload({"type": "flow", "body": "Sign up", "flow_cta": "Start", "flow_id": "F1", "flow_token": "tok", "screen": "WELCOME", "data": {"x": 1}})
    params = p["interactive"]["action"]["parameters"]
    assert p["interactive"]["action"]["name"] == "flow"
    assert params["flow_id"] == "F1"
    assert params["flow_action_payload"] == {"screen": "WELCOME", "data": {"x": 1}}
    assert "mode" not in params


def test_template_payload_positional_and_buttons():
    p = payload({
        "type": "template", "name": "order_update", "language": "en_US",
        "header": {"type": "image", "id_or_url": "https://x/p.jpg"},
        "body_params": ["Asha", "#42"],
        "buttons": [{"index": 0, "sub_type": "url", "value": "42"}, {"index": 1, "sub_type": "quick_reply", "value": "STOP"}],
    })
    t = p["template"]
    assert t["name"] == "order_update" and t["language"] == {"code": "en_US"}
    assert t["components"] == [
        {"type": "header", "parameters": [{"type": "image", "image": {"link": "https://x/p.jpg"}}]},
        {"type": "body", "parameters": [{"type": "text", "text": "Asha"}, {"type": "text", "text": "#42"}]},
        {"type": "button", "sub_type": "url", "index": "0", "parameters": [{"type": "text", "text": "42"}]},
        {"type": "button", "sub_type": "quick_reply", "index": "1", "parameters": [{"type": "payload", "payload": "STOP"}]},
    ]


def test_template_named_params_and_raw_components():
    t = TemplateMessage(name="x", body_params={"first_name": "Asha"}, components=[{"type": "footer"}]).to_payload(TO)["template"]
    assert t["components"][0] == {"type": "body", "parameters": [{"type": "text", "parameter_name": "first_name", "text": "Asha"}]}
    assert t["components"][-1] == {"type": "footer"}


def test_template_without_params_has_no_components():
    assert "components" not in TemplateMessage(name="hello_world").to_payload(TO)["template"]


# ------------------------------------------------------------------ validation


def _err(data):
    with pytest.raises(MessageValidationError) as exc:
        parse_message(data)
    return str(exc.value)


def test_too_many_buttons():
    msg = _err({"type": "buttons", "body": "x", "buttons": [{"id": str(i), "title": f"t{i}"} for i in range(4)]})
    assert "buttons" in msg and "at most 3" in msg


def test_button_title_too_long_reports_length():
    msg = _err({"type": "buttons", "body": "x", "buttons": [{"id": "a", "title": "Yes, confirm my order now"}]})
    assert msg.startswith("Invalid message: buttons[0].title:")
    assert "at most 20" in msg and "got 25" in msg


def test_duplicate_button_ids():
    assert "unique" in _err({"type": "buttons", "body": "x", "buttons": [{"id": "a", "title": "A"}, {"id": "a", "title": "B"}]})


def test_list_total_rows():
    sections = [{"title": "A", "rows": [{"id": f"a{i}", "title": "r"} for i in range(6)]}, {"title": "B", "rows": [{"id": f"b{i}", "title": "r"} for i in range(6)]}]
    assert "at most 10 rows" in _err({"type": "list", "body": "x", "button_text": "Pick", "sections": sections})


def test_list_multi_section_needs_titles():
    sections = [{"rows": [{"id": "a", "title": "r"}]}, {"rows": [{"id": "b", "title": "r"}]}]
    assert "title" in _err({"type": "list", "body": "x", "button_text": "Pick", "sections": sections})


def test_unknown_type_lists_valid_types():
    msg = _err({"type": "carousel", "body": "x"})
    assert "carousel" in msg and "'buttons'" in msg


def test_extra_field_rejected():
    assert "foo: unknown field" in _err({"type": "text", "body": "hi", "foo": 1})


def test_cta_url_requires_http():
    assert "http" in _err({"type": "cta_url", "body": "x", "display_text": "Go", "url": "ftp://x"})


def test_flow_requires_exactly_one_identifier():
    assert "exactly one" in _err({"type": "flow", "body": "x", "flow_cta": "Go"})


def test_template_media_header_needs_source():
    assert "an image header needs 'id_or_url'" in _err({"type": "template", "name": "x", "header": {"type": "image"}})


def test_models_pass_through():
    m = TextMessage(body="hi")
    assert parse_message(m) is m


# ------------------------------------------------------------------ compat builder


def test_legacy_message_data_builder():
    d = _MessageData(TO)
    assert d.text_message("hi")["text"]["body"] == "hi"
    assert d.document_message("1", filename="a.pdf", caption="c")["document"] == {"id": "1", "filename": "a.pdf", "caption": "c"}
    assert d.image_message("https://x/i.png")["image"] == {"link": "https://x/i.png"}


def test_model_classes_importable_from_package():
    assert ButtonsMessage and DocumentMessage and ImageMessage


# ------------------------------------------------------------------ carousel


def test_carousel_template_payload():
    t = payload({
        "type": "template", "name": "summer_recipes",
        "cards": [
            {"header": {"type": "image", "id_or_url": "https://x/1.jpg"}},
            {"header": {"type": "video", "id_or_url": "VID"}, "body_params": ["20%"], "buttons": [{"index": 0, "sub_type": "quick_reply", "value": "c2"}]},
        ],
    })["template"]
    assert t["components"] == [{
        "type": "carousel",
        "cards": [
            {"card_index": 0, "components": [{"type": "header", "parameters": [{"type": "image", "image": {"link": "https://x/1.jpg"}}]}]},
            {"card_index": 1, "components": [
                {"type": "header", "parameters": [{"type": "video", "video": {"id": "VID"}}]},
                {"type": "body", "parameters": [{"type": "text", "text": "20%"}]},
                {"type": "button", "sub_type": "quick_reply", "index": "0", "parameters": [{"type": "payload", "payload": "c2"}]},
            ]},
        ],
    }]


def test_carousel_card_header_must_be_media():
    msg = _err({"type": "template", "name": "x", "cards": [{"header": {"type": "text", "text": "hi"}}]})
    assert "cards[0].header" in msg and "image or a video" in msg


def test_carousel_card_needs_header():
    assert "cards[0].header" in _err({"type": "template", "name": "x", "cards": [{"body_params": ["a"]}]})
