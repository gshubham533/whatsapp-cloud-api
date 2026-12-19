"""Minimal FastAPI webhook.

    pip install whatsapp-cloud-api fastapi uvicorn
    export WA_PHONE_NUMBER_ID=... WA_TOKEN=... WA_VERIFY_TOKEN=... WA_APP_SECRET=...
    uvicorn examples.fastapi_webhook:app --port 8000
"""
import json
import os

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.responses import PlainTextResponse

from whatsapp_cloud_api import WhatsApp, incoming_messages, verify_signature, verify_subscription

app = FastAPI()
wa = WhatsApp(os.environ["WA_PHONE_NUMBER_ID"], os.environ["WA_TOKEN"])


@app.get("/webhook", response_class=PlainTextResponse)
def verify(request: Request):
    challenge = verify_subscription(request.query_params, os.environ["WA_VERIFY_TOKEN"])
    if challenge is None:
        raise HTTPException(status_code=403)
    return challenge


def handle(payload: dict) -> None:
    # the client uses blocking requests, so run it off the event loop
    wa.record_inbound(payload)
    for msg in incoming_messages(payload):
        wa.send_text_message(msg.from_, f"Got it: {msg.to_llm_text()}", reply_to_message_id=msg.id)


@app.post("/webhook")
async def receive(request: Request, background: BackgroundTasks):
    raw = await request.body()
    if not verify_signature(raw, request.headers.get("x-hub-signature-256"), os.environ["WA_APP_SECRET"]):
        raise HTTPException(status_code=401)
    background.add_task(handle, json.loads(raw))
    return {"ok": True}  # answer fast; Meta retries slow webhooks
