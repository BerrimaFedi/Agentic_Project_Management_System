"""Long-term memory in the LangGraph Store (MEM-3).

The namespace always starts with the id of the logged-in user, taken from the session and never from
the model or the request body, so one user cannot reach another user's memories.
"""
import uuid
from typing import Literal

from langgraph.store.base import BaseStore

from app.context import get_context

Scope = Literal["user", "project"]
_store: BaseStore | None = None


def set_store(store: BaseStore) -> None:
    global _store
    _store = store


def store() -> BaseStore:
    assert _store is not None, "memory store is not open"
    return _store


def _namespace(scope: Scope) -> tuple[str, ...]:
    ctx = get_context()
    if not ctx.user_id or (scope == "project" and not ctx.project_id):
        raise PermissionError("no user or project in this run")
    base = ("users", ctx.user_id)
    return (*base, "projects", str(ctx.project_id)) if scope == "project" else (*base, "preferences")


async def remember(scope: Scope, text: str) -> str:
    key = uuid.uuid4().hex
    await store().aput(_namespace(scope), key, {"text": text[:500]})
    return key


async def memories(scope: Scope) -> list[dict[str, str]]:
    found = await store().asearch(_namespace(scope), limit=30)
    return [{"id": m.key, "scope": scope, "text": m.value["text"]} for m in found]


async def forget(scope: Scope, memory_id: str) -> bool:
    if not await store().aget(_namespace(scope), memory_id):
        return False
    await store().adelete(_namespace(scope), memory_id)
    return True


async def recall() -> list[str]:
    """What the agents should know about this user and this project."""
    return [m["text"] for scope in ("user", "project") for m in await memories(scope)]
