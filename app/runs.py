"""Run the graph of a thread in the background and stream its events to the browser."""
import asyncio
import json
import time
from collections.abc import AsyncIterator
from dataclasses import replace
from typing import Any

from fastapi import HTTPException
from langchain_core.messages import AIMessageChunk
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

from app import db, tracing
from app.auth import redis
from app.context import get_context, set_context
from app.interactions import record
from app.llm import InvalidOutput, QuotaExhausted
from app.logs import log

Event = dict[str, Any]
_graph: CompiledStateGraph[Any, Any, Any, Any] | None = None
_tasks: set[asyncio.Task[None]] = set()


def set_graph(graph: CompiledStateGraph[Any, Any, Any, Any]) -> None:
    global _graph
    _graph = graph


def graph() -> CompiledStateGraph[Any, Any, Any, Any]:
    assert _graph is not None, "graph is not ready"
    return _graph


def _config(thread_id: str) -> Any:
    return {"configurable": {"thread_id": thread_id}, "recursion_limit": 100}


async def clear_locks() -> None:
    """A restart ended every run, so their locks are stale."""
    async for key in redis().scan_iter("running:*"):
        await redis().delete(key)


async def thread_state(thread_id: str) -> Event:
    """What the interface needs to show a thread again: pending question, approval or interrupted run."""
    snapshot = await graph().aget_state(_config(thread_id))
    pending = snapshot.interrupts[0].value if snapshot.interrupts else None
    running = bool(await redis().exists(f"running:{thread_id}"))
    return {"running": running, "pending": pending, "interrupted": bool(snapshot.next) and not pending and not running}


async def start(thread_id: str, name: str, graph_input: Any) -> AsyncIterator[str]:
    """Start a run and return its event stream. The run continues if the browser disconnects."""
    if not await redis().set(f"running:{thread_id}", "1", nx=True, ex=3600):
        raise HTTPException(409, "This conversation is already working. Wait for it to finish.")
    set_context(replace(get_context(), trace_id=tracing.new_trace_id()))
    if isinstance(graph_input, Command):
        await record("approval" if isinstance(graph_input.resume, dict) else "user_message", content=graph_input.resume)
    elif graph_input and graph_input.get("messages"):
        await record("user_message", content=graph_input["messages"][-1].content)
    queue: asyncio.Queue[Event | None] = asyncio.Queue()
    task = asyncio.create_task(_run(thread_id, name, graph_input, queue))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return _events(queue)


async def _events(queue: asyncio.Queue[Event | None]) -> AsyncIterator[str]:
    while True:
        try:
            event = await asyncio.wait_for(queue.get(), timeout=15)
        except TimeoutError:
            yield ": keep-alive\n\n"
            continue
        if event is None:
            return
        yield f"data: {json.dumps(event, ensure_ascii=False, default=str)}\n\n"


async def _run(thread_id: str, name: str, graph_input: Any, queue: asyncio.Queue[Event | None]) -> None:
    config: Any = {**_config(thread_id), "callbacks": tracing.callbacks(), "run_name": name}
    trace_id = get_context().trace_id
    started, error = time.monotonic(), None
    log("run_started", run=name)
    try:
        with tracing.traced_run(name):
            async for _, mode, chunk in graph().astream(
                    graph_input, config, stream_mode=["custom", "messages", "updates"], subgraphs=True):
                for event in _translate(mode, chunk):
                    queue.put_nowait(event)
        log("run_finished", run=name)
    except Exception as exc:
        error = type(exc).__name__
        log("run_failed", level=40, run=name, error_type=type(exc).__name__, error=str(exc)[:500])
        await record("error", step=name, error_type=type(exc).__name__, message=str(exc)[:500])
        if isinstance(exc, QuotaExhausted):
            text = f"The model quota is used up. {exc}. Your progress is saved: press Continue later."
        elif isinstance(exc, InvalidOutput):
            text = "The model kept returning invalid output. Your progress is saved: press Continue to try again."
        else:
            text = f"Something went wrong (trace {trace_id}). Your progress is saved: press Continue to try again."
        queue.put_nowait({"type": "error", "text": text})
    finally:
        await _save_run(name, round((time.monotonic() - started) * 1000), error)
        await redis().delete(f"running:{thread_id}")
        queue.put_nowait({"type": "state", "trace_id": trace_id, **await thread_state(thread_id)})
        queue.put_nowait(None)


async def _save_run(name: str, duration_ms: int, error: str | None) -> None:
    ctx = get_context()
    await db.execute("INSERT INTO runs (trace_id, user_id, session_id, thread_id, project_id, name, duration_ms, error)"
                     " VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                     ctx.trace_id, ctx.user_id, ctx.session_id, ctx.thread_id, ctx.project_id, name, duration_ms, error)


def _translate(mode: str, chunk: Any) -> list[Event]:
    if mode == "custom":
        return [chunk]
    if mode == "messages":
        message, meta = chunk
        # Only the orchestrator's own words are streamed, not the JSON written by the other agents.
        if isinstance(message, AIMessageChunk) and message.text and "structured" not in (meta.get("tags") or []):
            return [{"type": "token", "text": str(message.text)}]
        return []
    messages = [m for update in chunk.values() if isinstance(update, dict) for m in _own_messages(update)]
    return [{"type": "message", "id": m.id, "text": str(m.text)} for m in messages]


def _own_messages(update: Event) -> list[Any]:
    """Messages written by say(): their id is the id of the stored interaction (used by feedback)."""
    found = update.get("messages") or []
    return [m for m in found if str(getattr(m, "id", "") or "").startswith("i")] if isinstance(found, list) else []
