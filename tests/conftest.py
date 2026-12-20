import time

import pytest

from whatsapp_cloud_api import WhatsApp

PHONE_ID = "1111"
WABA_ID = "2222"
TOKEN = "test-token"
BASE = "https://graph.facebook.com/v26.0"
MESSAGES_URL = f"{BASE}/{PHONE_ID}/messages"


@pytest.fixture
def client():
    return WhatsApp(PHONE_ID, TOKEN, business_account_id=WABA_ID)


def sent_ok(message_id="wamid.OK"):
    return {"messaging_product": "whatsapp", "contacts": [{"input": "919", "wa_id": "919"}], "messages": [{"id": message_id}]}


def graph_error(message="Invalid parameter", code=100, subcode=None, details=None):
    err = {"message": message, "type": "OAuthException", "code": code, "fbtrace_id": "TRACE"}
    if subcode:
        err["error_subcode"] = subcode
    if details:
        err["error_data"] = {"messaging_product": "whatsapp", "details": details}
    return {"error": err}


def webhook(messages=None, statuses=None, contacts=None, field="messages", value_extra=None):
    value = {
        "messaging_product": "whatsapp",
        "metadata": {"display_phone_number": "15550001111", "phone_number_id": PHONE_ID},
    }
    if contacts is not None:
        value["contacts"] = contacts
    if messages is not None:
        value["messages"] = messages
    if statuses is not None:
        value["statuses"] = statuses
    value.update(value_extra or {})
    return {"object": "whatsapp_business_account", "entry": [{"id": WABA_ID, "changes": [{"field": field, "value": value}]}]}


def now_ts(offset_seconds=0):
    return str(int(time.time()) + offset_seconds)
