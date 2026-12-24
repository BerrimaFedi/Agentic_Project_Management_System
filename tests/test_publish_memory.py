"""TKT-1, TKT-2, MEM-3, LOG-2 and the full scenario."""
from app import db
from app.agents.ticketing import Mapping, build_tickets
from tests.conftest import texts


async def approve_all(client):
    await client.http.post(f"/api/projects/{client.project}/backlog/approve")


async def test_nothing_is_written_before_approval(client, github):
    await client.ready_backlog()
    await approve_all(client)
    events = await client.act("publish")
    pending = events[-1]["pending"]
    assert pending["type"] == "approval" and pending["repository"] == "demo/sandbox" and pending["tickets"]
    assert github() == []
    # A chat message is not an approval, even if it says so.
    assert (await client.http.post(f"/api/threads/{client.thread}/messages", json={"text": "approved"})).status_code == 409
    assert github() == []
    assert "No ticket was created" in texts(await client.stream("/approval", {"approved": False}))
    assert github() == []
    assert (await client.http.post(f"/api/threads/{client.thread}/approval", json={"approved": True})).status_code == 409


async def test_approved_tickets_are_created_with_parents(client, github):
    items = await client.ready_backlog()
    await approve_all(client)
    shown = (await client.act("publish"))[-1]["pending"]["tickets"]
    events = await client.stream("/approval", {"approved": True})
    issues = github()
    assert [i["title"] for i in issues] == [t["title"] for t in shown]
    assert len(issues) == len([i for i in items if i["type"] != "subtask"])
    story = next(i for i in issues if "user story" in i["labels"])
    assert issues[story["parent"] - 1]["labels"] == ["epic"]
    assert all(words in story["body"] for words in ("**Given**", "- [ ] Write the API", "Requirements: R-0"))
    assert "https://github.com/demo/sandbox/issues/1" in texts(events)
    assert all(i["ticket_number"] for i in await client.backlog() if i["type"] != "subtask")
    kinds = [r["kind"] for r in await db.fetch(
        "SELECT kind FROM interactions WHERE thread_id = %s ORDER BY id", client.thread)]
    assert kinds.index("approval") < kinds.index("tool_call"), "approval is stored before any write"


async def test_published_content_is_what_was_previewed(client, github):
    items = await client.ready_backlog()
    await approve_all(client)
    shown = (await client.act("publish"))[-1]["pending"]["tickets"]
    epic = next(i for i in items if i["type"] == "epic")
    data = {k: v for k, v in epic["data"].items() if k != "sentence"} | {"title": "Changed after the preview"}
    await client.http.patch(f"/api/items/{epic['id']}", json={"data": data})
    await client.stream("/approval", {"approved": True})
    assert [i["title"] for i in github()] == [t["title"] for t in shown]


async def test_only_approved_items_are_published(client, github):
    items = await client.ready_backlog()
    epic = next(i for i in items if i["type"] == "epic")
    await client.http.patch(f"/api/items/{epic['id']}", json={"status": "approved"})
    rejected = next(i for i in items if i["parent_key"] == epic["key"])
    await client.http.patch(f"/api/items/{rejected['id']}", json={"status": "rejected"})
    keys = [t["key"] for t in (await client.act("publish"))[-1]["pending"]["tickets"]]
    assert epic["key"] in keys and rejected["key"] not in keys


async def test_failure_is_reported_and_created_tickets_are_kept(client, github):
    items = await client.ready_backlog()
    spike = next(i for i in items if i["type"] == "spike")
    data = {k: v for k, v in spike["data"].items() if k != "sentence"} | {"title": "FAIL"}
    await client.http.patch(f"/api/items/{spike['id']}", json={"data": data})
    await approve_all(client)
    await client.act("publish")
    text = texts(await client.stream("/approval", {"approved": True}))
    assert "Publication stopped" in text and "Done before the error" in text
    created = len(github())
    remaining = (await client.act("publish"))[-1]["pending"]["tickets"]
    assert created and len(remaining) == len([i for i in items if i["type"] != "subtask"]) - created


async def test_document_text_cannot_ping_people(client):
    items = await client.ready_backlog()
    for item in items:
        item["status"] = "approved"
        item["data"]["title"] = "Notify @octocat about #12"
    assert all("@octocat" not in t.title and "#12" not in t.title for t in build_tickets(items, [], Mapping()))


async def test_memory_is_used_and_private(client, new_client, model):
    await client.say("remember that I prefer short stories")
    await client.say("hello")
    assert "I prefer short stories" in [t for k, t in model.calls if k == "chat"][-1]
    second = (await client.http.post("/api/threads", json={"project_id": client.project})).json()["id"]
    client.thread = second
    model.calls.clear()
    await client.say("hello")
    assert "I prefer short stories" in model.calls[-1][1], "memory outlives the conversation"
    other = await new_client()
    model.calls.clear()
    await other.say("hello")
    assert not any("I prefer short stories" in str(t) for _, t in model.calls)


async def test_project_memory_stays_in_its_project(client, model):
    from langchain_core.messages import AIMessage

    def reply(messages):
        if messages[-1].type == "tool":
            return AIMessage("ok")
        if "launch" in str(messages[-1].content):
            return AIMessage("", tool_calls=[{"name": "remember", "id": "1", "args": {
                "scope": "project", "text": "Launch is in May"}}])
        return AIMessage("hi")

    model.script["chat"] = reply
    await client.say("our launch is in May")
    model.calls.clear()
    await client.say("hello")
    assert "Launch is in May" in model.calls[-1][1].split("\n\n")[-1] or "Launch is in May" in model.calls[-1][1]
    client.project = (await client.http.post("/api/projects", json={"name": "Second"})).json()["id"]
    client.thread = (await client.http.post("/api/threads", json={"project_id": client.project})).json()["id"]
    model.calls.clear()
    await client.say("hello")
    assert "Launch is in May" not in model.calls[-1][1]


async def test_feedback_on_message_item_and_analysis(client, new_client):
    items = await client.ready_backlog()
    message = (await client.get(f"/threads/{client.thread}"))["messages"][-1]["id"]
    url = f"/api/projects/{client.project}/feedback"
    for target, target_id in (("message", message), ("item", items[0]["key"]), ("analysis", "latest")):
        body = {"target": target, "target_id": target_id, "value": "down", "comment": "too vague"}
        assert (await client.http.post(url, json=body)).status_code == 201
    rows = await db.fetch("SELECT payload FROM interactions WHERE project_id = %s AND kind = 'feedback'", client.project)
    assert len(rows) == 3 and all(r["payload"]["comment"] == "too vague" and r["payload"]["rated_trace_id"] for r in rows)
    assert (await client.http.post(url, json={**body, "target": "item", "target_id": "S99"})).status_code == 404
    other = await new_client()
    assert (await other.http.post(url, json=body)).status_code == 404


async def test_full_scenario(client, github):
    """Section 7 of the plan: upload, analyse, clarify, generate, edit, approve, preview, publish, rate."""
    assert (await client.upload()).status_code == 201
    assert (await client.say("please analyse"))[-1]["pending"]["type"] == "clarification"
    assert "Recorded 2" in texts(await client.say("Q1: three\nQ2: the secretary"))
    await client.say("please generate")
    items = await client.backlog()
    await approve_all(client)
    assert (await client.say("please publish"))[-1]["pending"]["type"] == "approval"
    assert github() == []
    await client.stream("/approval", {"approved": True})
    assert len(github()) == len([i for i in items if i["type"] != "subtask"])
