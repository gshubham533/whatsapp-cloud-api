"""Minimal Flask webhook: verify, check the signature, parse events, echo text back.

    pip install whatsapp-cloud-api flask
    export WA_PHONE_NUMBER_ID=... WA_TOKEN=... WA_VERIFY_TOKEN=... WA_APP_SECRET=...
    flask --app examples/flask_webhook.py run --port 8000

Expose it with a tunnel (e.g. ngrok) and set the callback URL in the Meta app dashboard.
"""
import os

from flask import Flask, request

from whatsapp_cloud_api import IncomingMessage, StatusUpdate, WhatsApp, parse_webhook, verify_signature, verify_subscription

app = Flask(__name__)
wa = WhatsApp(os.environ["WA_PHONE_NUMBER_ID"], os.environ["WA_TOKEN"])
VERIFY_TOKEN = os.environ["WA_VERIFY_TOKEN"]
APP_SECRET = os.environ["WA_APP_SECRET"]


@app.get("/webhook")
def verify():
    challenge = verify_subscription(request.args, VERIFY_TOKEN)
    return (challenge, 200) if challenge is not None else ("forbidden", 403)


@app.post("/webhook")
def receive():
    if not verify_signature(request.get_data(), request.headers.get("X-Hub-Signature-256"), APP_SECRET):
        return "bad signature", 401

    payload = request.get_json(force=True)
    wa.record_inbound(payload)  # keeps the 24-hour window up to date

    for event in parse_webhook(payload):
        if isinstance(event, IncomingMessage):
            print(f"{event.profile_name} ({event.from_}): {event.to_llm_text()}")
            wa.mark_as_read(event.id)
            if event.reply_id == "yes":
                wa.send_text_message(event.from_, "Great, confirmed!")
            elif event.type == "text":
                wa.send_reply_buttons(event.from_, f"You said: {event.text}. Confirm?", [("yes", "Yes"), ("no", "No")])
        elif isinstance(event, StatusUpdate):
            print(f"message {event.id} is {event.status}")
    return "ok", 200
