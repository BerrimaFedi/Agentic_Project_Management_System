"""Append-only store of everything that happens (LOG-1)."""
import json
from typing import Literal

from psycopg.types.json import Jsonb

from app import db
from app.context import get_context
from app.logs import log, redact

Kind = Literal[
    "user_message", "agent_message", "tool_call", "tool_result", "output", "approval_request",
    "approval", "human_edit", "feedback", "upload", "error",
]


async def record(kind: Kind, **payload: object) -> int:
    ctx = get_context()
    row = await db.fetch_one(
        "INSERT INTO interactions (kind, user_id, session_id, thread_id, project_id, trace_id, payload)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id",
        kind, ctx.user_id, ctx.session_id, ctx.thread_id, ctx.project_id, ctx.trace_id,
        Jsonb(payload, dumps=_dumps),
    )
    assert row
    log("interaction", kind=kind, interaction_id=row["id"])
    return int(row["id"])


def _dumps(obj: object) -> str:
    # \u0000 is valid JSON but PostgreSQL refuses it
    return redact(json.dumps(obj, ensure_ascii=False, default=str)).replace("\\u0000", "")
