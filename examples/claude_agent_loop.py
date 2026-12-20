"""A WhatsApp agent powered by Claude that picks the right message type itself.

Incoming webhook -> IncomingMessage.to_llm_content() -> Claude, with the tools
from WhatsApp.as_tools() -> WhatsApp.handle_tool_call() -> tool results back to
Claude, until it ends its turn.

    pip install whatsapp-cloud-api anthropic flask
    ant auth login   # or set ANTHROPIC_API_KEY
    export WA_PHONE_NUMBER_ID=... WA_TOKEN=... WA_BUSINESS_ACCOUNT_ID=... WA_VERIFY_TOKEN=... WA_APP_SECRET=...
    flask --app examples/claude_agent_loop.py run --port 8000

History is kept in memory per user. Use a real store in production.
"""
import json
import os
import threading
from collections import defaultdict

import anthropic
from flask import Flask, request

from whatsapp_cloud_api import IncomingMessage, InMemoryStore, WhatsApp, parse_webhook, verify_signature, verify_subscription

MODEL = "claude-opus-5-5"
SYSTEM = (
    "You are the WhatsApp assistant for a small online tea shop. "
    "You can reply ONLY by calling send_whatsapp_message; plain text you write is never shown to the user. "
    "Choose the message type that fits: buttons for 2-3 choices, list for 4-10, cta_url for links, "
    "location_request when you need an address, and text otherwise. Keep messages short and friendly. "
    "Send exactly one message per user turn unless more are clearly needed, then stop."
)
MAX_TOOL_ROUNDS = 5

claude = anthropic.Anthropic()
wa = WhatsApp(
    os.environ["WA_PHONE_NUMBER_ID"],
    os.environ["WA_TOKEN"],
    business_account_id=os.environ.get("WA_BUSINESS_ACCOUNT_ID"),
    conversation_store=InMemoryStore(),
    enforce_window=True,  # free-form sends outside 24h come back to Claude as fixable errors
    unknown_window="block",  # no recorded inbound message = treat the window as closed
)
TOOLS = wa.as_tools(format="anthropic")
history = defaultdict(list)  # wa_id -> Claude messages
locks = defaultdict(threading.Lock)


def run_agent(msg: IncomingMessage) -> None:
    with locks[msg.from_]:
        messages = history[msg.from_]
        content = msg.to_llm_content(wa, include_media=True)
        content.insert(0, {"type": "text", "text": f"[WhatsApp user {msg.profile_name or ''} wa_id={msg.from_}]"})
        messages.append({"role": "user", "content": content})
        wa.mark_as_read(msg.id, typing_indicator=True)

        for _ in range(MAX_TOOL_ROUNDS):
            response = claude.beta.messages.create(
                model=MODEL,
                max_tokens=16000,
                system=SYSTEM,
                tools=TOOLS,
                messages=messages,
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",  # re-run on a fallback model if the request is declined
            )
            # append the full content (keeps thinking blocks intact for the next turn)
            messages.append({"role": "assistant", "content": response.content})

            if response.stop_reason == "refusal":
                wa.send_text_message(msg.from_, "Sorry, I can't help with that here.")
                return
            if response.stop_reason == "pause_turn":
                continue
            if response.stop_reason != "tool_use":
                return  # end_turn: Claude is done

            results = []
            for block in response.content:
                if block.type == "tool_use":
                    result = wa.handle_tool_call(block.name, block.input)
                    results.append({
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": json.dumps(result),
                        "is_error": not result.get("ok", False),
                    })
            # all results for this turn go back in one user message
            messages.append({"role": "user", "content": results})


app = Flask(__name__)


@app.get("/webhook")
def verify():
    challenge = verify_subscription(request.args, os.environ["WA_VERIFY_TOKEN"])
    return (challenge, 200) if challenge is not None else ("forbidden", 403)


@app.post("/webhook")
def receive():
    if not verify_signature(request.get_data(), request.headers.get("X-Hub-Signature-256"), os.environ["WA_APP_SECRET"]):
        return "bad signature", 401
    payload = request.get_json(force=True)
    wa.record_inbound(payload)
    for event in parse_webhook(payload):
        if isinstance(event, IncomingMessage):
            threading.Thread(target=run_agent, args=(event,), daemon=True).start()
    return "ok", 200  # answer fast; Meta retries slow webhooks
