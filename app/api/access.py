"""Ownership checks. Another user's object answers 404, exactly like one that does not exist."""
from dataclasses import replace
from uuid import UUID

from fastapi import HTTPException

from app import db
from app.auth import User
from app.context import get_context, set_context


async def own_project(user: User, project_id: UUID) -> db.Row:
    row = await db.fetch_one("SELECT id::text, name FROM projects WHERE id = %s AND owner_id = %s", project_id, user.id)
    if not row:
        raise HTTPException(404, "Project not found.")
    set_context(replace(get_context(), project_id=row["id"]))
    return row


async def own_thread(user: User, thread_id: UUID) -> db.Row:
    row = await db.fetch_one("SELECT id::text, project_id::text, title FROM threads WHERE id = %s AND user_id = %s",
                             thread_id, user.id)
    if not row:
        raise HTTPException(404, "Conversation not found.")
    set_context(replace(get_context(), project_id=row["project_id"], thread_id=row["id"]))
    return row


async def own_item(user: User, item_id: UUID) -> db.Row:
    row = await db.fetch_one(
        "SELECT i.id::text, i.key, i.type, i.status, i.data, i.project_id::text FROM backlog_items i"
        " JOIN projects p ON p.id = i.project_id WHERE i.id = %s AND p.owner_id = %s", item_id, user.id)
    if not row:
        raise HTTPException(404, "Backlog item not found.")
    set_context(replace(get_context(), project_id=row["project_id"]))
    return row
