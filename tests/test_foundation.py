"""MEM-1, MEM-2, OBS-2, LOG-1, UI-1."""
import asyncio
import json
import logging

import psycopg
import pytest
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

from app import db, runs
from app.agents.workflow import build_graph
from app.config import get_settings
from app.context import RunContext, set_context
from app.logs import JsonFormatter
from tests.conftest import texts


async def test_login_is_required(client):
    client.http.cookies.clear()
    assert (await client.http.get("/api/me")).status_code == 401
    wrong = await client.http.post("/api/login", json={"username": client.username, "password": "wrong-password"})
    assert wrong.status_code == 401
    good = await client.http.post("/api/login", json={"username": client.username, "password": "password123"})
    assert good.status_code == 200 and "httponly" in good.headers["set-cookie"].lower()
    assert (await client.get("/me"))["username"] == client.username


async def test_password_is_hashed_and_logout_ends_session(client):
    row = await db.fetch_one("SELECT password_hash FROM users WHERE username = %s", client.username)
    assert row and row["password_hash"].startswith("$argon2id$")
    cookies = dict(client.http.cookies)
    await client.http.post("/api/logout")
    assert (await client.http.get("/api/me", cookies=cookies)).status_code == 401


async def test_users_cannot_reach_each_others_data(client, new_client):
    await client.upload()
    other = await new_client()
    http = other.http
    paths = [f"/api/threads/{client.thread}", f"/api/projects/{client.project}/documents",
             f"/api/projects/{client.project}/backlog", f"/api/projects/{client.project}/analysis",
             f"/api/threads?project_id={client.project}"]
    assert [(await http.get(p)).status_code for p in paths] == [404] * len(paths)
    assert (await http.post(f"/api/threads/{client.thread}/messages", json={"text": "hi"})).status_code == 404
    assert (await http.post(f"/api/threads/{client.thread}/approval", json={"approved": True})).status_code == 404
    assert (await http.post("/api/threads", json={"project_id": client.project})).status_code == 404


async def test_chat_streams_tokens_then_message(client):
    events = await client.say("hello")
    kinds = [e["type"] for e in events]
    assert "token" in kinds and kinds[-1] == "state"
    assert texts(events) == "Hello from the fake model"


async def test_users_work_at_the_same_time(client, new_client):
    other = await new_client()
    results = await asyncio.gather(client.say("hello"), other.say("hello"))
    assert all(texts(r) == "Hello from the fake model" for r in results)


async def test_history_is_kept_between_messages(client, model):
    await client.say("my first sentence")
    await client.say("hello again")
    assert "my first sentence" in [text for kind, text in model.calls if kind == "chat"][-1]
    assert [m["role"] for m in (await client.get(f"/threads/{client.thread}"))["messages"]] == ["user", "agent"] * 2


async def test_thread_resumes_after_restart(client, monkeypatch):
    await client.upload()
    await client.act("analyse")
    # A new process has a new connection pool, a new checkpointer and a new graph.
    async with AsyncPostgresSaver.from_conn_string(get_settings().database_url) as saver:
        monkeypatch.setattr(runs, "_graph", build_graph(saver))
        state = await client.get(f"/threads/{client.thread}")
        assert state["pending"]["type"] == "clarification"
        assert "Recorded 2 answer(s)" in texts(await client.say("Q1: three\nQ2: the secretary"))


async def test_failed_run_can_continue(client, model):
    await client.upload()
    model.script["CritiqueOut"] = [RuntimeError("network down")]
    events = await client.act("analyse")
    assert texts(events, "error") and events[-1]["interrupted"]
    del model.script["CritiqueOut"]
    extracted = sum(kind == "ProfileOut" for kind, _ in model.calls)
    events = await client.act("continue")
    assert "requirements" in texts(events)
    assert sum(kind == "ProfileOut" for kind, _ in model.calls) == extracted, "finished steps must not run again"


async def test_interactions_have_ids_and_are_append_only(client):
    await client.say("status please")
    rows = await db.fetch("SELECT * FROM interactions WHERE thread_id = %s ORDER BY id", client.thread)
    assert [r["kind"] for r in rows] == ["user_message", "tool_call", "tool_result", "agent_message"]
    assert all(r["user_id"] and r["session_id"] and r["project_id"] and r["trace_id"] for r in rows)
    assert len({r["trace_id"] for r in rows}) == 1
    for sql in ("UPDATE interactions SET kind = 'x'", "DELETE FROM interactions", "TRUNCATE interactions"):
        with pytest.raises(psycopg.errors.RaiseException):
            await db.execute(sql)


def test_logs_are_json_with_ids_and_without_secrets():
    set_context(RunContext(user_id="u1", session_id="s1", thread_id="t1", trace_id="tr1"))
    message = "key gsk_abcdefghijklmnop mail jane@example.com url redis://:hunter2@redis:6379"
    entry = json.loads(JsonFormatter().format(logging.LogRecord("x", 20, "f", 1, message, (), None)))
    assert (entry["user_id"], entry["session_id"], entry["thread_id"], entry["trace_id"]) == ("u1", "s1", "t1", "tr1")
    assert not any(secret in entry["message"] for secret in ("gsk_abc", "jane@", "hunter2"))
