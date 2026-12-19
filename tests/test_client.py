import json
import os

import pytest
import responses
from conftest import BASE, MESSAGES_URL, PHONE_ID, TOKEN, WABA_ID, graph_error, sent_ok

from whatsapp_cloud_api import WhatsApp, WhatsAppAPIError, WhatsAppError
from whatsapp_cloud_api.whatsappcloudapi import WhatsApp as LegacyImportPath


def body(call):
    return json.loads(call.request.body)


@responses.activate
def test_send_text_sets_auth_and_returns_response(client):
    responses.post(MESSAGES_URL, json=sent_ok())
    r = client.send_text_message("919", "hello")
    assert r.status_code == 200
    call = responses.calls[0]
    assert call.request.headers["Authorization"] == f"Bearer {TOKEN}"
    assert body(call)["text"]["body"] == "hello"
    assert WhatsApp.message_id(r) == "wamid.OK"


@responses.activate
def test_legacy_import_path_and_positional_args():
    responses.post(f"https://graph.facebook.com/v17.0/{PHONE_ID}/messages", json=sent_ok())
    wa = LegacyImportPath(PHONE_ID, TOKEN, "v17.0")
    wa.send_image_message("919", "https://x/i.jpg", "cap", "wamid.R")
    b = body(responses.calls[0])
    assert b["image"] == {"link": "https://x/i.jpg", "caption": "cap"}
    assert b["context"] == {"message_id": "wamid.R"}


@responses.activate
def test_send_document_message_bug_fixed(client):
    responses.post(MESSAGES_URL, json=sent_ok())
    client.send_document_message("919", "55", filename="invoice.pdf", caption="Your invoice", reply_to_message_id="wamid.Q")
    b = body(responses.calls[0])
    assert b["document"] == {"id": "55", "filename": "invoice.pdf", "caption": "Your invoice"}
    assert b["context"] == {"message_id": "wamid.Q"}


@responses.activate
def test_send_media_message_caption_on_image_no_longer_crashes(client):
    responses.post(MESSAGES_URL, json=sent_ok())
    responses.post(MESSAGES_URL, json=sent_ok())
    responses.post(MESSAGES_URL, json=sent_ok())
    client.send_media_message("919", "IMAGE", "1", caption="hi")
    client.send_media_message("919", "audio", "2", caption="ignored")
    client.send_media_message("919", "document", "3", caption="c", file_name="a.pdf")
    assert body(responses.calls[0])["image"] == {"id": "1", "caption": "hi"}
    assert body(responses.calls[1])["audio"] == {"id": "2"}
    assert body(responses.calls[2])["document"] == {"id": "3", "filename": "a.pdf", "caption": "c"}


@responses.activate
def test_send_audio_keeps_typo_keyword(client):
    responses.post(MESSAGES_URL, json=sent_ok())
    client.send_audio_message(to="919", aduio_id_or_url="7")
    assert body(responses.calls[0])["audio"] == {"id": "7"}


@responses.activate
def test_errors_return_response_by_default(client):
    responses.post(MESSAGES_URL, json=graph_error(), status=400)
    r = client.send_text_message("919", "x")
    assert r.status_code == 400


@responses.activate
def test_raise_on_error_maps_graph_error():
    responses.post(MESSAGES_URL, json=graph_error("Recipient not allowed", code=131030, details="not in allowed list"), status=400)
    wa = WhatsApp(PHONE_ID, TOKEN, raise_on_error=True)
    with pytest.raises(WhatsAppAPIError) as exc:
        wa.send_text_message("919", "x")
    e = exc.value
    assert e.code == 131030 and e.status_code == 400 and e.fbtrace_id == "TRACE"
    assert "not in allowed list" in str(e)


@responses.activate
def test_new_wrappers(client):
    for _ in range(7):
        responses.post(MESSAGES_URL, json=sent_ok())
    client.send_reply_buttons("919", "Confirm?", [("y", "Yes"), {"id": "n", "title": "No"}])
    client.send_list_message("919", "Pick", "Open", [{"title": "A", "rows": [{"id": "1", "title": "One"}]}])
    client.send_cta_url("919", "Track", "Open", "https://t.example")
    client.send_location_request("919", "Where?")
    client.send_template_message("919", "hello_world")
    client.send_location("919", 1.0, 2.0, name="Here")
    client.mark_as_read("wamid.IN", typing_indicator=True)
    kinds = [body(c).get("interactive", {}).get("type") or body(c).get("type") for c in responses.calls[:6]]
    assert kinds == ["button", "list", "cta_url", "location_request_message", "template", "location"]
    assert body(responses.calls[6]) == {"messaging_product": "whatsapp", "status": "read", "message_id": "wamid.IN", "typing_indicator": {"type": "text"}}


# ------------------------------------------------------------------ media


@responses.activate
def test_upload_media_legacy_returns_id(client):
    responses.post(f"{BASE}/{PHONE_ID}/media", json={"id": "M1"})
    assert client.upload_media("a.png", b"data", "image/png") == "M1"


@responses.activate
def test_upload_media_file(client, tmp_path):
    f = tmp_path / "photo.png"
    f.write_bytes(b"\x89PNG")
    responses.post(f"{BASE}/{PHONE_ID}/media", json={"id": "M2"})
    assert client.upload_media_file(str(f)) == "M2"
    assert b"photo.png" in responses.calls[0].request.body


def _mock_media(mime="audio/ogg; codecs=opus"):
    responses.get(f"{BASE}/M9", json={"url": "https://lookaside.fbsbx.com/m9", "mime_type": mime, "id": "M9"})
    responses.get("https://lookaside.fbsbx.com/m9", body=b"BYTES")


@responses.activate
def test_download_media_sends_auth_to_media_url(client):
    _mock_media()
    assert client.download_media("M9") == b"BYTES"
    assert responses.calls[1].request.headers["Authorization"] == f"Bearer {TOKEN}"


@responses.activate
def test_download_media_to_dir_uses_clean_extension(client, tmp_path):
    _mock_media()
    path = client.download_media_to("M9", str(tmp_path / "new" / "dir") + "/")
    assert path.endswith(".ogg") and os.path.basename(path).startswith("whatsapp_audio_")
    with open(path, "rb") as fh:
        assert fh.read() == b"BYTES"


@responses.activate
def test_get_media_url_legacy_creates_directory(client, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _mock_media("image/jpeg")
    path = client.get_media_url("M9")
    assert path.startswith(os.path.join("media", "image")) and path.endswith(".jpg")
    assert os.path.exists(path)


@responses.activate
def test_delete_media(client):
    responses.delete(f"{BASE}/M9", json={"success": True})
    assert client.delete_media("M9") is True


# ------------------------------------------------------------------ business


@responses.activate
def test_list_templates_follows_paging(client):
    responses.get(
        f"{BASE}/{WABA_ID}/message_templates",
        json={"data": [{"name": "a"}], "paging": {"next": "https://graph.facebook.com/v26.0/next-page"}},
    )
    responses.get("https://graph.facebook.com/v26.0/next-page", json={"data": [{"name": "b"}]})
    assert [t["name"] for t in client.list_templates(status="APPROVED")] == ["a", "b"]


def test_business_methods_need_waba():
    wa = WhatsApp(PHONE_ID, TOKEN)
    with pytest.raises(WhatsAppError, match="business_account_id"):
        wa.list_templates()


@responses.activate
def test_create_and_delete_template(client):
    responses.post(f"{BASE}/{WABA_ID}/message_templates", json={"id": "T1", "status": "PENDING", "category": "UTILITY"})
    responses.delete(f"{BASE}/{WABA_ID}/message_templates", json={"success": True})
    r = client.create_template("order_update", "utility", "en_US", [{"type": "BODY", "text": "Hi {{1}}"}])
    assert r["id"] == "T1"
    assert body(responses.calls[0])["category"] == "UTILITY"
    assert client.delete_template("order_update") is True
    assert "name=order_update" in responses.calls[1].request.url


@responses.activate
def test_api_errors_raise_for_data_methods(client):
    responses.get(f"{BASE}/{WABA_ID}/message_templates", json=graph_error("bad token", code=190), status=401)
    with pytest.raises(WhatsAppAPIError) as exc:
        client.list_templates()
    assert exc.value.code == 190


@responses.activate
def test_business_profile(client):
    responses.get(f"{BASE}/{PHONE_ID}/whatsapp_business_profile", json={"data": [{"about": "We sell tea", "messaging_product": "whatsapp"}]})
    responses.post(f"{BASE}/{PHONE_ID}/whatsapp_business_profile", json={"success": True})
    assert client.get_business_profile()["about"] == "We sell tea"
    assert client.update_business_profile(about="Tea and coffee") is True
    assert body(responses.calls[1]) == {"messaging_product": "whatsapp", "about": "Tea and coffee"}


@responses.activate
def test_phone_numbers(client):
    responses.get(f"{BASE}/{WABA_ID}/phone_numbers", json={"data": [{"id": PHONE_ID}]})
    responses.get(f"{BASE}/{PHONE_ID}", json={"id": PHONE_ID, "quality_rating": "GREEN"})
    assert client.list_phone_numbers() == [{"id": PHONE_ID}]
    assert client.get_phone_number()["quality_rating"] == "GREEN"


@responses.activate
def test_upload_template_media(client):
    responses.post(f"{BASE}/app/uploads", json={"id": "upload:SESSION"})
    responses.post(f"{BASE}/upload:SESSION", json={"h": "HANDLE"})
    assert client.upload_template_media("image/png", b"png") == "HANDLE"
    assert responses.calls[0].request.headers["Authorization"] == f"OAuth {TOKEN}"
    assert responses.calls[1].request.headers["file_offset"] == "0"
