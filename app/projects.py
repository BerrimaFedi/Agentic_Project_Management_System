"""Read and write the analysis, the clarifications and the backlog of a project."""
from typing import Any

from psycopg.types.json import Jsonb

from app import db
from app.agents.schemas import Analysis, Item, ItemData


async def save_analysis(project_id: str, analysis: Analysis) -> None:
    async with db.pool().connection() as conn, conn.transaction():
        row = await (await conn.execute("INSERT INTO analyses (project_id, data) VALUES (%s, %s) RETURNING id",
                                        (project_id, Jsonb(analysis.model_dump())))).fetchone()
        assert row
        for q in analysis.issues:
            await conn.execute(
                "INSERT INTO clarifications (analysis_id, project_id, key, kind, problem, question, sections)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (row["id"], project_id, q.key, q.kind, q.problem, q.question, Jsonb(q.sections)))


async def latest_analysis(project_id: str) -> Analysis | None:
    row = await db.fetch_one("SELECT data FROM analyses WHERE project_id = %s ORDER BY id DESC LIMIT 1", project_id)
    return Analysis.model_validate(row["data"]) if row else None


async def clarifications(project_id: str) -> list[db.Row]:
    """Questions of the latest analysis, with their answers."""
    return await db.fetch(
        "SELECT key, kind, problem, question, sections, answer FROM clarifications WHERE analysis_id ="
        " (SELECT max(id) FROM analyses WHERE project_id = %s) ORDER BY id", project_id)


async def save_answers(project_id: str, answers: dict[str, str]) -> None:
    for key, answer in answers.items():
        await db.execute(
            "UPDATE clarifications SET answer = %s WHERE key = %s AND analysis_id ="
            " (SELECT max(id) FROM analyses WHERE project_id = %s)", answer, key, project_id)


async def replace_backlog(project_id: str, items: list[Item]) -> None:
    ids: dict[str, Any] = {}
    async with db.pool().connection() as conn, conn.transaction():
        await conn.execute("DELETE FROM backlog_items WHERE project_id = %s", (project_id,))
        for position, item in enumerate(items):
            row = await (await conn.execute(
                "INSERT INTO backlog_items (project_id, parent_id, key, type, position, data)"
                " VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
                (project_id, ids.get(item.parent_key or ""), item.key, item.type, position,
                 Jsonb(item.data.model_dump())))).fetchone()
            assert row
            ids[item.key] = row["id"]


async def backlog(project_id: str) -> list[db.Row]:
    rows = await db.fetch(
        "SELECT i.id::text, i.key, p.key AS parent_key, i.type, i.status, i.data, i.ticket_number, i.ticket_url,"
        " i.published_hash"
        " FROM backlog_items i LEFT JOIN backlog_items p ON p.id = i.parent_id"
        " WHERE i.project_id = %s ORDER BY i.position, length(i.key), i.key", project_id)
    for row in rows:
        row["data"]["sentence"] = ItemData.model_validate(row["data"]).sentence
    return rows


async def language(project_id: str) -> str:
    """Language of the backlog, as written in the prompts."""
    row = await db.fetch_one("SELECT language FROM projects WHERE id = %s", project_id)
    return "French" if row and row["language"] == "fr" else "English"


async def has_published_tickets(project_id: str) -> bool:
    return bool(await db.fetch_one(
        "SELECT 1 FROM backlog_items WHERE project_id = %s AND ticket_number IS NOT NULL LIMIT 1", project_id))
