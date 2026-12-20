"""Expose the client to LLM agents as tools.

    tools = client.as_tools(format="anthropic")
    response = anthropic_client.messages.create(..., tools=tools)
    for block in response.content:
        if block.type == "tool_use":
            result = client.handle_tool_call(block.name, block.input)

The library never calls an LLM itself: it supplies the schema, the guidance,
validation errors the model can fix, and conversation-window state.
"""
import copy
import json
import re
from typing import TYPE_CHECKING, Any, Dict, List, Literal, Optional

import requests

from .exceptions import MessageValidationError, WhatsAppAPIError, WhatsAppError, WindowClosedError
from .messages import message_json_schema

if TYPE_CHECKING:  # pragma: no cover
    from .whatsappcloudapi import WhatsApp

SEND_TOOL = "send_whatsapp_message"
WINDOW_TOOL = "get_conversation_window"

TYPE_GUIDE = """Send one WhatsApp message to a user. Pick the message type that best fits what you want the user to see or do:
- text: normal conversational replies.
- buttons: 2-3 quick choices (yes/no, confirm/cancel). Max 3 buttons, titles max 20 chars.
- list: 4-10 options in a menu (products, time slots, categories). Max 10 rows total; row titles max 24 chars.
- cta_url: a single button that opens a link (payment, tracking, booking).
- location_request: ask the user to share their location.
- image / video / document / audio / sticker: media by media id or public https URL.
- location: send a map pin. contacts: share contact cards.
- reaction: react to one of the user's messages with an emoji.
- flow: open a WhatsApp Flow form for multi-field input.
- template: a pre-approved template. It is the ONLY type allowed when the 24-hour customer service window is closed (more than 24 hours since the user's last message, or the user never wrote). Templates may be billed.
Prefer buttons or list over asking the user to type an option. Keep messages short.
If the result has ok=false, read the error, fix the message and call the tool again."""

_VAR_RE = re.compile(r"\{\{\s*([\w.]+)\s*\}\}")


# --------------------------------------------------------------------------- #
# schema helpers
# --------------------------------------------------------------------------- #


def _inline_refs(schema: Dict[str, Any]) -> Dict[str, Any]:
    """Resolve $ref/$defs, drop titles and the OpenAPI 'discriminator' keyword,
    and turn oneOf into anyOf for broad provider compatibility."""
    defs = schema.get("$defs", {})

    def walk(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node:
                name = node["$ref"].split("/")[-1]
                resolved = walk(copy.deepcopy(defs[name]))
                extra = {k: walk(v) for k, v in node.items() if k != "$ref"}
                resolved.update(extra)
                return resolved
            out = {}
            for k, v in node.items():
                if k in ("$defs", "discriminator"):
                    continue
                if k == "title" and isinstance(v, str):
                    continue
                if k == "oneOf":
                    k = "anyOf"
                out[k] = walk(v)
            return out
        if isinstance(node, list):
            return [walk(v) for v in node]
        return node

    return walk(schema)


def send_tool_input_schema() -> Dict[str, Any]:
    message = _inline_refs(message_json_schema())
    message["description"] = "The message to send. Set 'type' first, then that type's fields."
    return {
        "type": "object",
        "properties": {
            "to": {
                "type": "string",
                "description": "Recipient's WhatsApp number in international format, digits only (e.g. 919876543210).",
            },
            "message": message,
        },
        "required": ["to", "message"],
    }


def window_tool_input_schema() -> Dict[str, Any]:
    return {
        "type": "object",
        "properties": {"to": {"type": "string", "description": "User's WhatsApp number."}},
        "required": ["to"],
    }


# --------------------------------------------------------------------------- #
# templates
# --------------------------------------------------------------------------- #


def summarize_template(t: Dict[str, Any]) -> Dict[str, Any]:
    """Reduce a Graph API template object to what an agent needs to fill it in."""
    summary: Dict[str, Any] = {
        "name": t.get("name"),
        "language": t.get("language"),
        "category": t.get("category"),
        "parameter_format": t.get("parameter_format", "POSITIONAL"),
        "header": None,
        "body_variables": [],
        "body_preview": None,
        "buttons": [],
    }
    for comp in t.get("components") or []:
        ctype = (comp.get("type") or "").upper()
        if ctype == "HEADER":
            fmt = (comp.get("format") or "TEXT").upper()
            summary["header"] = {"format": fmt, "variables": _VAR_RE.findall(comp.get("text") or "")}
        elif ctype == "BODY":
            text = comp.get("text") or ""
            summary["body_variables"] = _VAR_RE.findall(text)
            summary["body_preview"] = text if len(text) <= 200 else text[:197] + "..."
        elif ctype == "BUTTONS":
            summary["buttons"] = _summarize_buttons(comp)
        elif ctype == "CAROUSEL":
            cards = []
            for card in comp.get("cards") or []:
                c: Dict[str, Any] = {"header": None, "body_variables": [], "buttons": []}
                for cc in card.get("components") or []:
                    cctype = (cc.get("type") or "").upper()
                    if cctype == "HEADER":
                        c["header"] = (cc.get("format") or "IMAGE").upper()
                    elif cctype == "BODY":
                        c["body_variables"] = _VAR_RE.findall(cc.get("text") or "")
                    elif cctype == "BUTTONS":
                        c["buttons"] = _summarize_buttons(cc)
                cards.append(c)
            summary["carousel_cards"] = cards
    return summary


def _summarize_buttons(comp: Dict[str, Any]) -> List[Dict[str, Any]]:
    out = []
    for i, b in enumerate(comp.get("buttons") or []):
        btype = (b.get("type") or "").upper()
        out.append(
            {
                "index": i,
                "type": btype,
                "text": b.get("text"),
                "needs_value": btype == "COPY_CODE" or bool(_VAR_RE.search(b.get("url") or "")),
            }
        )
    return out


def describe_catalog(catalog: List[Dict[str, Any]], max_templates: int = 30) -> str:
    if not catalog:
        return "No approved templates are available, so nothing can be sent once the 24-hour window is closed."
    lines = ["Approved templates (use with type=template, exact name and language):"]
    for s in catalog[:max_templates]:
        bits = [f"{s['name']} ({s['language']}, {s['category']})"]
        if s.get("header") and s["header"]["format"] != "TEXT":
            bits.append(f"header={s['header']['format'].lower()} (needs header.id_or_url)")
        elif s.get("header") and s["header"]["variables"]:
            bits.append("header text variable")
        if s.get("body_variables"):
            style = "named" if s.get("parameter_format") == "NAMED" else "positional"
            bits.append(f"body_params {style}: {', '.join(s['body_variables'])}")
        btn = [f"#{b['index']} {b['type'].lower()}" for b in s.get("buttons", []) if b.get("needs_value")]
        if btn:
            bits.append("buttons needing values: " + ", ".join(btn))
        cards = s.get("carousel_cards")
        if cards:
            kinds = sorted({(c.get("header") or "IMAGE").lower() for c in cards})
            card_bits = [f"carousel of {len(cards)} cards: pass 'cards' with exactly {len(cards)} entries in order, each with header {{type: {'|'.join(kinds)}, id_or_url}}"]
            for i, c in enumerate(cards):
                extra = []
                if c.get("body_variables"):
                    extra.append(f"body_params {', '.join(c['body_variables'])}")
                cb = [f"#{b['index']} {b['type'].lower()}" for b in c.get("buttons", []) if b.get("needs_value")]
                if cb:
                    extra.append("buttons " + ", ".join(cb))
                if extra:
                    card_bits.append(f"card {i}: " + "; ".join(extra))
            bits.append(" / ".join(card_bits))
        if s.get("body_preview"):
            bits.append(f'text: "{s["body_preview"]}"')
        lines.append("- " + "; ".join(bits))
    if len(catalog) > max_templates:
        lines.append(f"... and {len(catalog) - max_templates} more.")
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# public entry points (wrapped by WhatsApp.as_tools / handle_tool_call)
# --------------------------------------------------------------------------- #


def _format_tool(name: str, description: str, schema: Dict[str, Any], format: str) -> Dict[str, Any]:
    if format == "openai":
        return {"type": "function", "function": {"name": name, "description": description, "parameters": schema}}
    if format == "anthropic":
        return {"name": name, "description": description, "input_schema": schema}
    raise ValueError("format must be 'anthropic' or 'openai'")


def as_tools(
    client: "WhatsApp",
    format: Literal["anthropic", "openai"] = "anthropic",
    include_templates: bool = True,
    include_window_tool: Optional[bool] = None,
) -> List[Dict[str, Any]]:
    description = TYPE_GUIDE
    if include_templates and client.business_account_id:
        try:
            description += "\n\n" + describe_catalog(client.template_catalog())
        except (WhatsAppError, requests.RequestException):
            pass  # catalog is a hint; never block tool creation on it
    tools = [_format_tool(SEND_TOOL, description, send_tool_input_schema(), format)]
    if include_window_tool is None:
        include_window_tool = client.conversation_store is not None
    if include_window_tool:
        tools.append(
            _format_tool(
                WINDOW_TOOL,
                "Check whether the 24-hour customer service window with a user is open. "
                "If open is false, only type=template messages can be sent. open=null means unknown.",
                window_tool_input_schema(),
                format,
            )
        )
    return tools


def handle_tool_call(client: "WhatsApp", name: str, tool_input: Any) -> Dict[str, Any]:
    """Execute a tool call. Never raises for expected failures: returns {"ok": False, "error": ...}."""
    if isinstance(tool_input, str):
        try:
            tool_input = json.loads(tool_input)
        except ValueError:
            return {"ok": False, "error": "tool input must be a JSON object"}
    if not isinstance(tool_input, dict):
        return {"ok": False, "error": "tool input must be a JSON object"}

    to = tool_input.get("to")
    if not to or not isinstance(to, str):
        return {"ok": False, "error": "'to' is required: the recipient's WhatsApp number as a string"}

    if name == WINDOW_TOOL:
        return {"ok": True, **client.conversation_window(to)}

    if name != SEND_TOOL:
        return {"ok": False, "error": f"unknown tool '{name}'"}

    message = tool_input.get("message")
    if isinstance(message, str):
        try:
            message = json.loads(message)
        except ValueError:
            return {"ok": False, "error": "'message' must be an object with a 'type' field"}
    if not isinstance(message, dict):
        return {"ok": False, "error": "'message' must be an object with a 'type' field"}

    try:
        response = client.send(to, message, raise_on_error=True)
    except MessageValidationError as e:
        return {"ok": False, "error_type": "validation", "error": str(e)}
    except WindowClosedError as e:
        return {"ok": False, "error_type": "window_closed", "error": str(e)}
    except WhatsAppAPIError as e:
        return {"ok": False, "error_type": "api", "error": str(e), "code": e.code}
    except requests.RequestException as e:
        return {"ok": False, "error_type": "network", "error": f"network error: {e}"}

    result: Dict[str, Any] = {"ok": True, "type": message.get("type")}
    try:
        result["message_id"] = response.json()["messages"][0]["id"]
    except (ValueError, KeyError, IndexError, TypeError):
        pass
    return result
