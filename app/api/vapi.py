"""Webhook for Vapi, which runs the phone line, speech and language model.

Vapi ignores any response that is not HTTP 200, and the caller would hear
nothing useful. So failures inside a tool come back as a result the agent can
explain to the caller.
"""
import json
import logging
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.security import require_vapi_secret
from app.db import get_session
from app.services import registration

log = logging.getLogger("vapi")
router = APIRouter(prefix="/vapi", tags=["voice agent"], dependencies=[Depends(require_vapi_secret)])

FAILED = {
    "status": "failed",
    "next": "Tell the caller there is a system problem and nothing was saved. Offer to try once more. "
            "If it fails again, apologize, ask them to call back later, and end the call.",
}

NOT_CONFIRMED = {
    "status": "not_confirmed",
    "next": "The caller has not answered since the read-back. Ask if everything is correct, and wait for the answer.",
}


@router.post("/webhook")
def webhook(body: Annotated[dict[str, Any], Body()], session: Annotated[Session, Depends(get_session)]):
    message = body.get("message") or {}
    call_id = (message.get("call") or {}).get("id")
    kind = message.get("type")
    if not call_id:
        return {}
    if kind == "tool-calls":
        calls = message.get("toolCallList") or []
        answered = caller_answered((message.get("artifact") or {}).get("messages") or [])
        return {"results": [run_tool(session, call_id, call, answered) for call in calls]}
    if kind == "end-of-call-report":
        artifact = message.get("artifact") or {}
        registration.finish_call(
            session, call_id, message.get("endedReason"), artifact.get("transcript"), parse_time(message.get("endedAt"))
        )
    return {}


def caller_answered(messages: list[dict[str, Any]]) -> bool:
    """Has the caller said anything since the last read-back? True when the history does not show one."""
    for message in reversed(messages):
        if message.get("role") == "user":
            return True
        if message.get("role") == "tool_call_result" and message.get("name") == "review_details":
            return False
    return True


def run_tool(session: Session, call_id: str, tool_call: dict[str, Any], answered: bool) -> dict[str, str]:
    function = tool_call.get("function") or {}
    name = function.get("name", "")
    try:
        args = function.get("arguments") or {}
        args = json.loads(args) if isinstance(args, str) else args
        if name == "save_details" and not answered:
            log.info("save refused for call %s: no answer since the read-back", call_id)
            result = NOT_CONFIRMED
        else:
            result = registration.TOOLS[name](session, call_id, args)
    except SQLAlchemyError as error:
        session.rollback()
        log.error("database error in %s for call %s: %s", name, call_id, type(error).__name__)
        result = FAILED
    except Exception:
        session.rollback()
        log.exception("tool %s failed for call %s", name, call_id)
        result = FAILED
    # Vapi needs a single-line string.
    return {"toolCallId": tool_call.get("id", ""), "name": name, "result": json.dumps(result, ensure_ascii=False)}


def parse_time(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
