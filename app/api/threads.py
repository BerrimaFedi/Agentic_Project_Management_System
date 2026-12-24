"""Conversations: list, history, messages, actions and the approval of a publication."""
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from langchain_core.messages import HumanMessage
from langgraph.types import Command
from pydantic import BaseModel, Field

from app import db, runs
from app.api.access import own_project, own_thread
from app.auth import CurrentUser

router = APIRouter(prefix="/api")


class NewThread(BaseModel):
    project_id: UUID
    title: str = Field(default="New conversation", min_length=1, max_length=100)


class ThreadChange(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=100)
    archived: bool | None = None


class Message(BaseModel):
    text: str = Field(min_length=1, max_length=8000)


class ActionBody(BaseModel):
    action: Literal["analyse", "generate", "publish", "continue"]


class Approval(BaseModel):
    approved: bool


@router.get("/threads")
async def list_threads(user: CurrentUser, project_id: UUID, archived: bool = False) -> list[db.Row]:
    await own_project(user, project_id)
    return await db.fetch("SELECT id::text, title, updated_at FROM threads WHERE user_id = %s AND project_id = %s"
                          " AND archived = %s ORDER BY updated_at DESC", user.id, project_id, archived)


@router.post("/threads", status_code=201)
async def create_thread(user: CurrentUser, body: NewThread) -> db.Row:
    await own_project(user, body.project_id)
    row = await db.fetch_one("INSERT INTO threads (user_id, project_id, title) VALUES (%s, %s, %s)"
                             " RETURNING id::text, title", user.id, body.project_id, body.title)
    assert row
    return row


@router.patch("/threads/{thread_id}", status_code=204)
async def change_thread(user: CurrentUser, thread_id: UUID, body: ThreadChange) -> None:
    await own_thread(user, thread_id)
    await db.execute("UPDATE threads SET title = coalesce(%s, title), archived = coalesce(%s, archived) WHERE id = %s",
                     body.title, body.archived, thread_id)


@router.get("/threads/{thread_id}")
async def get_thread(user: CurrentUser, thread_id: UUID) -> dict[str, object]:
    thread = await own_thread(user, thread_id)
    messages = await db.fetch(
        "SELECT id, kind, payload FROM interactions WHERE thread_id = %s"
        " AND kind IN ('user_message', 'agent_message') ORDER BY id", thread_id)
    return {**thread, **await runs.thread_state(str(thread_id)), "messages": [
        {"id": f"i{m['id']}", "role": "user" if m["kind"] == "user_message" else "agent",
         "text": m["payload"].get("content") or m["payload"].get("text") or ""} for m in messages]}


async def _stream(thread_id: UUID, name: str, graph_input: object) -> StreamingResponse:
    events = await runs.start(str(thread_id), name, graph_input)
    await db.execute("UPDATE threads SET updated_at = now() WHERE id = %s", thread_id)
    return StreamingResponse(events, media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


async def _pending(thread_id: UUID) -> str | None:
    pending = (await runs.thread_state(str(thread_id)))["pending"]
    return pending["type"] if pending else None


@router.post("/threads/{thread_id}/messages")
async def send_message(user: CurrentUser, thread_id: UUID, body: Message) -> StreamingResponse:
    thread = await own_thread(user, thread_id)
    pending = await _pending(thread_id)
    if pending == "approval":
        raise HTTPException(409, "Approve or reject the ticket preview first.")
    if thread["title"] == "New conversation":
        await db.execute("UPDATE threads SET title = %s WHERE id = %s", body.text[:60], thread_id)
    if pending == "clarification":
        return await _stream(thread_id, "clarification", Command(resume=body.text))
    return await _stream(thread_id, "chat", {"messages": [HumanMessage(body.text)], "action": "chat"})


@router.post("/threads/{thread_id}/actions")
async def run_action(user: CurrentUser, thread_id: UUID, body: ActionBody) -> StreamingResponse:
    await own_thread(user, thread_id)
    state = await runs.thread_state(str(thread_id))
    if state["pending"]:
        raise HTTPException(409, "Answer the pending question or preview first.")
    if body.action == "continue":
        if not state["interrupted"]:
            raise HTTPException(409, "There is nothing to continue.")
        return await _stream(thread_id, "continue", None)
    return await _stream(thread_id, body.action, {"action": body.action})


@router.post("/threads/{thread_id}/approval")
async def approve(user: CurrentUser, thread_id: UUID, body: Approval) -> StreamingResponse:
    """The only way to let the publication continue (TKT-2)."""
    await own_thread(user, thread_id)
    if await _pending(thread_id) != "approval":
        raise HTTPException(409, "There is no preview to approve.")
    return await _stream(thread_id, "publication", Command(resume={"approved": body.approved}))
