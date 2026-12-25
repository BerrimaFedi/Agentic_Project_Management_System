"""Usage metrics (OBS-3) and the user's own memories (MEM-5)."""
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException

from app import db, memory
from app.api.access import own_project
from app.auth import CurrentUser
from app.interactions import record

router = APIRouter(prefix="/api")


@router.get("/usage")
async def usage(user: CurrentUser) -> dict[str, object]:
    """Latency, errors, tokens and feedback of the logged-in user."""
    agents = await db.fetch(
        "SELECT agent, model, count(*) AS calls, count(*) FILTER (WHERE NOT valid) AS invalid,"
        " sum(input_tokens)::int AS input_tokens, sum(output_tokens)::int AS output_tokens,"
        " avg(latency_ms)::int AS latency_ms FROM llm_calls WHERE user_id = %s GROUP BY agent, model ORDER BY agent, model",
        user.id)
    steps = await db.fetch(
        "SELECT name, count(*) AS runs, count(error) AS errors, avg(duration_ms)::int AS average_ms,"
        " percentile_cont(0.95) WITHIN GROUP (ORDER BY duration_ms)::int AS p95_ms"
        " FROM runs WHERE user_id = %s GROUP BY name ORDER BY name", user.id)
    runs = await db.fetch(
        "SELECT r.created_at, r.name, r.duration_ms, r.error, r.trace_id, count(c.id) AS calls,"
        " coalesce(sum(c.input_tokens + c.output_tokens), 0)::int AS tokens"
        " FROM runs r LEFT JOIN llm_calls c ON c.trace_id = r.trace_id WHERE r.user_id = %s"
        " GROUP BY r.trace_id ORDER BY r.created_at DESC LIMIT 20", user.id)
    feedback = await db.fetch_one(
        "SELECT count(*) FILTER (WHERE payload->>'value' = 'up') AS up, count(*) FILTER (WHERE payload->>'value' = 'down')"
        " AS down FROM interactions WHERE kind = 'feedback' AND user_id = %s", user.id)
    return {"agents": agents, "steps": steps, "runs": runs, "feedback": feedback}


@router.get("/projects/{project_id}/memories")
async def list_memories(user: CurrentUser, project_id: UUID) -> list[dict[str, str]]:
    await own_project(user, project_id)
    return await memory.memories("user") + await memory.memories("project")


@router.delete("/projects/{project_id}/memories/{scope}/{memory_id}", status_code=204)
async def delete_memory(user: CurrentUser, project_id: UUID, scope: Literal["user", "project"], memory_id: str) -> None:
    await own_project(user, project_id)
    if not await memory.forget(scope, memory_id):
        raise HTTPException(404, "Memory not found.")
    await record("human_edit", action="delete_memory", scope=scope)
