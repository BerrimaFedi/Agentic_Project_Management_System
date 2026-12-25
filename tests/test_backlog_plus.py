"""BKL-5, BKL-6, BKL-7, TKT-3, TKT-4."""
import csv
import io
import json
from pathlib import Path

from langchain_core.messages import AIMessage

from app import db
from app.agents.quality import ready_problems
from app.agents.schemas import Item, ItemData
from tests import fake_model
from tests.conftest import texts


async def publish(client):
    await client.http.post(f"/api/projects/{client.project}/backlog/approve")
    preview = (await client.act("publish"))[-1]["pending"]
    if not preview:
        return []
    await client.stream("/approval", {"approved": True})
    return preview["tickets"]


def chat_tool(name, **args):
    return lambda messages: (AIMessage(f"Result: {messages[-1].content}") if messages[-1].type == "tool"
                             else AIMessage("", tool_calls=[{"name": name, "args": args, "id": "1"}]))


async def test_stories_are_estimated_and_prioritised(client):
    for story in [i for i in await client.ready_backlog() if i["type"] == "story"]:
        d = story["data"]
        assert d["points"] in (1, 2, 3, 5, 8, 13) and d["priority"] in ("must", "should", "could", "wont")
        assert d["points_reason"] and d["priority_reason"]


async def test_points_outside_fibonacci_are_retried(client, model):
    wrong = fake_model.stories("R-001 [")
    wrong["stories"][0]["points"] = 4
    model.script["StoriesOut"] = [wrong, fake_model.stories]
    assert all(i["data"]["points"] == 3 for i in await client.ready_backlog() if i["type"] == "story")
    assert "points" in [t for k, t in model.calls if k == "StoriesOut"][1].split("Your answer was invalid")[1]


async def test_failing_story_is_rewritten_once_then_flagged(client, model):
    def review(text):
        out = fake_model.review(text)
        for s in out["stories"]:
            if s["key"] == "S1":
                s.update(small=False, problem="Two goals in one story")
        return out

    model.script["ReviewOut"] = review
    items = {i["key"]: i for i in await client.ready_backlog()}
    assert [k for k, _ in model.calls].count("RewriteOut") == 1
    assert items["S1"]["data"]["title"] == "Better S1" and items["S1.1"]["parent_key"] == "S1"
    assert "INVEST (small): Two goals in one story" in items["S1"]["data"]["quality"]["problems"]
    assert items["S2"]["data"]["quality"]["problems"] == []


def test_definition_of_ready():
    data = {**fake_model.stories("R-001 [")["stories"][0], "points": 13}
    data["acceptance_criteria"][0]["then"] = "the page opens quickly"
    problems = " ".join(ready_problems(Item(key="S1", type="story", data=ItemData.model_validate(data))))
    assert "13 points" in problems and "quickly" in problems


async def test_rules_invented_by_the_model_are_flagged(client, model):
    def stories(text):
        out = fake_model.stories(text)
        out["stories"][0]["acceptance_criteria"][0]["then"] = "a penalty of €5 per day is added after 24 hours"
        return out

    model.script["StoriesOut"] = stories
    model.script["RewriteOut"] = lambda text: {"stories": [
        {**stories("R-001 [")["stories"][0], "key": s["key"], "requirement_ids": s["requirement_ids"]}
        for s in fake_model.rewrite(text)["stories"]]}
    items = {i["key"]: i for i in await client.ready_backlog()}
    problems = " ".join(items["S1"]["data"]["quality"]["problems"])
    assert "€5" in problems and "24 hours" not in problems, "24 hours is written in the specification"


async def test_split_and_merge_in_chat(client, model):
    before = await client.ready_backlog()
    first = next(i for i in before if i["key"] == "S1")
    model.script["StoriesOut"] = lambda text: {"stories": [
        {**fake_model.stories("R-001 [")["stories"][0], "title": f"Part {n}"} for n in (1, 2)]}
    model.script["chat"] = chat_tool("change_stories", change="split", keys=["story 1"], instruction="by step")
    assert "Split done" in texts(await client.say("split story 1"))
    after = {i["key"]: i for i in await client.backlog()}
    new = max((k for k in after if k[0] == "S" and "." not in k), key=lambda k: int(k[1:]))
    assert after["S1"]["data"]["title"] == "Part 1" and after["S1"]["id"] == first["id"]
    assert after[new]["data"]["title"] == "Part 2" and after[new]["parent_key"] == first["parent_key"]

    model.script["StoriesOut"] = lambda text: {"stories": [{**fake_model.stories("R-001 [")["stories"][0], "title": "One"}]}
    model.script["chat"] = chat_tool("change_stories", change="merge", keys=["S1", new], instruction="")
    assert "Merge done" in texts(await client.say("merge them"))
    after = {i["key"]: i for i in await client.backlog()}
    assert new not in after and f"{new}.1" not in after and after["S1"]["data"]["title"] == "One"
    edits = await db.fetch("SELECT payload FROM interactions WHERE project_id = %s AND kind = 'human_edit'"
                           " ORDER BY id", client.project)
    assert [e["payload"]["action"] for e in edits] == ["split", "merge"]


async def test_impossible_edit_is_explained(client, model):
    await client.ready_backlog()
    model.script["chat"] = chat_tool("change_stories", change="split", keys=["S99"], instruction="")
    assert "no story S99" in texts(await client.say("split story 99"))


async def test_publishing_again_updates_without_duplicates(client, github):
    items = await client.ready_backlog()
    first = await publish(client)
    assert {t["action"] for t in first} == {"create"}
    count = len(github())
    assert await publish(client) == [], "nothing changed, nothing to publish"
    epic = next(i for i in items if i["type"] == "epic")
    data = {k: v for k, v in epic["data"].items() if k != "sentence"} | {"title": "New title"}
    await client.http.patch(f"/api/items/{epic['id']}", json={"data": data})
    issues = github()
    issues[0]["labels"].append("added by a person")
    Path("/tmp/fake_github.json").write_text(json.dumps(issues))  # noqa: ASYNC240
    second = await publish(client)
    assert [(t["action"], t["title"]) for t in second] == [("update", "New title")]
    assert len(github()) == count and github()[0]["title"] == "New title"
    assert "added by a person" in github()[0]["labels"], "labels added by people are kept"


async def test_ticket_created_before_a_crash_is_found_again(client, github):
    await client.ready_backlog()
    await publish(client)
    count = len(github())
    # The database lost the ticket numbers, as after a crash between GitHub's answer and our save.
    await db.execute("UPDATE backlog_items SET ticket_number = NULL, published_hash = NULL WHERE project_id = %s",
                     client.project)
    assert await publish(client)
    assert len(github()) == count
    assert all(i["ticket_number"] for i in await client.backlog() if i["type"] != "subtask")


async def test_rejected_and_merged_tickets_are_closed(client, github, model):
    items = await client.ready_backlog()
    await publish(client)
    spike = next(i for i in items if i["type"] == "spike")
    await client.http.patch(f"/api/items/{spike['id']}", json={"status": "rejected"})
    merged = {i["key"]: i for i in await client.backlog()}["S2"]["ticket_number"]
    model.script["StoriesOut"] = lambda text: {"stories": [{**fake_model.stories("R-001 [")["stories"][0],
                                                            "requirement_ids": ["R-001", "R-002"]}]}
    model.script["chat"] = chat_tool("change_stories", change="merge", keys=["S1", "S2"], instruction="")
    await client.say("merge 1 and 2")
    preview = await publish(client)
    assert sorted(t["action"] for t in preview) == ["close", "close", "update"]
    assert github()[merged - 1]["state"] == "closed"
    assert await publish(client) == []


async def test_mapping_is_configurable(client, github, new_client):
    url = f"/api/projects/{client.project}/mapping"
    mapping = await client.get(f"/projects/{client.project}/mapping")
    assert mapping["priority_labels"]["must"] == "priority: must"
    mapping |= {"points_label": "SP{points}", "extra_labels": ["from-apm"], "link_parents": False, "subtasks": "issues",
                "issue_types": {"story": "Feature"}, "type_labels": {**mapping["type_labels"], "story": "story"}}
    assert (await client.http.put(url, json=mapping)).status_code == 200
    items = await client.ready_backlog()
    await publish(client)
    issues = github()
    assert len(issues) == len(items), "sub-tasks are published as issues too"
    story = next(i for i in issues if "story" in i["labels"])
    assert set(story["labels"]) == {"story", "priority: must", "SP3", "from-apm"}
    assert story["type"] == "Feature" and story["parent"] is None
    assert (await (await new_client()).http.put(url, json=mapping)).status_code == 404


async def test_backlog_is_exported(client, new_client):
    items = await client.ready_backlog()
    story = next(i for i in items if i["type"] == "story")
    data = {**story["data"], "title": "=HYPERLINK(1)", "goal": "to réserver"}
    data.pop("sentence")
    assert (await client.http.patch(f"/api/items/{story['id']}", json={"data": data})).status_code == 204
    url = f"/api/projects/{client.project}/backlog/export?format="
    files = {f: await client.http.get(url + f) for f in ("json", "csv", "md")}
    assert all(r.status_code == 200 and "attachment" in r.headers["content-disposition"] for r in files.values())
    assert [i["key"] for i in files["json"].json()] == [i["key"] for i in items]
    rows = list(csv.DictReader(io.StringIO(files["csv"].content.decode("utf-8-sig"))))
    row = next(r for r in rows if r["key"] == story["key"])
    assert len(rows) == len(items) and row["title"] == "'=HYPERLINK(1)" and "réserver" in row["text"]
    assert row["requirements"] and row["acceptance_criteria"].startswith("Given ")
    lines = files["md"].text.splitlines()
    assert all(any(i["key"] in line for line in lines) for i in items)
    assert (await client.http.get(url + "pdf")).status_code == 422
    assert (await (await new_client()).http.get(url + "json")).status_code == 404
