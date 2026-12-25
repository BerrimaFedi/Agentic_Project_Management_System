"""ANA-1 to ANA-4, BKL-1 to BKL-4, UI-2."""
import pytest
from langchain_core.messages import AIMessage

from app import db, llm
from app.agents.analyst import new_questions
from app.agents.backlog import check_stories
from app.agents.schemas import CritiqueOut, Issue, IssueOut, StoriesOut
from app.agents.workflow import split_answers
from tests import fake_model
from tests.conftest import texts


async def test_analysis_has_ids_and_sections(client):
    await client.upload()
    events = await client.act("analyse")
    result = await client.get(f"/projects/{client.project}/analysis")
    requirements = result["analysis"]["requirements"]
    assert [r["id"] for r in requirements] == ["R-001", "R-002", "R-003", "R-004"]
    assert requirements[1]["section"].endswith("2.1 Create a booking")
    assert [q["key"] for q in result["clarifications"]] == ["Q1", "Q2"]
    assert result["analysis"]["guidelines"]
    assert events[-1]["pending"]["type"] == "clarification"
    assert "Analyst: reading part 1 of 1" in texts(events, "progress")


async def test_invented_figures_are_refused(client, model):
    def invent(text):
        out = fake_model.refine(text)
        out["update"][0]["description"] = "Late members pay 5 EUR per day, up to 24 hours before (section 4)"
        return out

    model.script["RefineOut"] = [invent, fake_model.refine]
    await client.upload()
    await client.act("analyse")
    prompts = [text for kind, text in model.calls if kind == "RefineOut"]
    assert len(prompts) == 2 and "'5 EUR' is not in the specification" in prompts[1]
    assert "'24 hours' is not" not in prompts[1], "24 hours is written in the specification"
    assert "'4' is not" not in prompts[1], "a bare number is not an invented rule"


async def test_critic_loop_stops_at_the_limit(client, model):
    await client.upload()
    await client.act("analyse")  # the fake critic always finds a problem
    calls = [kind for kind, _ in model.calls]
    assert (calls.count("CritiqueOut"), calls.count("RefineOut")) == (2, 1)
    analysis = (await client.get(f"/projects/{client.project}/analysis"))["analysis"]
    assert analysis["requirements"][0]["title"] == "Refined need" and analysis["iterations"] == 2


async def test_critic_loop_stops_when_satisfied(client, model):
    model.script["CritiqueOut"] = {**fake_model.critique(""), "problems": []}
    await client.upload()
    await client.act("analyse")
    assert [k for k, _ in model.calls].count("RefineOut") == 0


async def test_answers_are_used_in_the_backlog(client, model):
    await client.upload()
    await client.act("analyse")
    events = await client.say("Q1: at most three per week")
    assert "Still open: Q2" in texts(events) and events[-1]["pending"]
    events = await client.say("skip")
    assert not events[-1]["pending"]
    await client.act("generate")
    prompts = [text for kind, text in model.calls if kind in ("PlanOut", "StoriesOut")]
    assert prompts and all("How many bookings? -> at most three per week" in p for p in prompts)
    assert "Who is admin?" in prompts[0], "open questions can become spikes"


async def test_free_text_answers_are_matched_by_the_model(client):
    await client.upload()
    await client.act("analyse")
    await client.say("I think three would be fine")
    asked = (await client.get(f"/projects/{client.project}/analysis"))["clarifications"]
    assert [q["answer"] for q in asked] == ["Three", None]


async def test_repeated_questions_are_dropped():
    old = Issue(key="Q1", kind="gap", problem="p", question="What penalty applies to late members?", sections=[])
    again = IssueOut(kind="gap", problem="p", question="What penalty applies to the late members?", sources=["C1"])
    other = IssueOut(kind="gap", problem="p", question="Which languages are needed?", sources=["C1"])
    assert await new_questions([again, other, other], [old]) == [other]


def test_split_answers():
    assert split_answers("Q1: yes, 3\nQ2 - no Q9: x", {"Q1", "Q2"}) == {"Q1": "yes, 3", "Q2": "no"}
    assert split_answers("nothing here", {"Q1"}) == {}


async def test_backlog_content_and_links(client):
    items = await client.ready_backlog()
    by_type = {t: [i for i in items if i["type"] == t] for t in ("epic", "story", "subtask", "enabler", "spike")}
    assert all(by_type.values())
    keys = {i["key"] for i in items}
    requirements = {r["id"]: r["section"] for r in
                    (await client.get(f"/projects/{client.project}/analysis"))["analysis"]["requirements"]}
    for item in items:
        assert item["data"]["requirement_ids"] and item["data"]["sections"]
        assert item["data"]["sections"] == [requirements[r] for r in item["data"]["requirement_ids"]]
    for story in by_type["story"]:
        assert story["parent_key"] in keys
        assert story["data"]["sentence"] == "As a Member, I want to book a room so that I can meet."
        assert len(story["data"]["acceptance_criteria"]) >= 2
        assert any(c["negative"] for c in story["data"]["acceptance_criteria"])
    assert {r for s in by_type["story"] for r in s["data"]["requirement_ids"]} == set(requirements)
    assert by_type["epic"][0]["data"]["guidelines"], "the guidelines used are named"


async def test_invalid_output_is_retried_with_the_errors(client, model):
    broken = fake_model.stories("R-001 [functional]")
    broken["stories"][0]["acceptance_criteria"] = [fake_model.criterion()]
    model.script["StoriesOut"] = [broken, "not json", fake_model.stories]
    items = await client.ready_backlog()
    assert [i for i in items if i["type"] == "story"]
    prompts = [text for kind, text in model.calls if kind == "StoriesOut"]
    assert "Your answer was invalid" in prompts[1] and "acceptance_criteria" in prompts[1]
    rows = await db.fetch("SELECT valid FROM llm_calls WHERE project_id = %s AND output_schema = 'StoriesOut'"
                          " ORDER BY id", client.project)
    assert [r["valid"] for r in rows][:3] == [False, False, True]


async def test_gives_up_after_the_maximum_attempts(client, model):
    model.script["CritiqueOut"] = "never valid"
    with pytest.raises(llm.InvalidOutput):
        await llm.structured("critic", CritiqueOut, "s", "u")
    assert len(model.calls) == 3


def test_story_rules():
    out = StoriesOut.model_validate(fake_model.stories("R-001 [functional]"))
    assert check_stories(out.stories, {"R-001"}, {"R-001"}) == []
    out.stories[0].acceptance_criteria[1].negative = False
    out.stories[0].requirement_ids = ["R-999"]
    errors = " ".join(check_stories(out.stories, {"R-001"}, {"R-001"}))
    assert "negative=true" in errors and "R-999" in errors and "R-001 is not covered" in errors


async def test_approve_reject_edit(client):
    items = await client.ready_backlog()
    story = next(i for i in items if i["type"] == "story")
    url = f"/api/items/{story['id']}"
    assert (await client.http.patch(url, json={"status": "approved"})).status_code == 204
    data = {**story["data"], "goal": "to book two rooms", "requirement_ids": ["R-999"]}
    data.pop("sentence")
    assert (await client.http.patch(url, json={"data": data})).status_code == 204
    after = {i["key"]: i for i in await client.backlog()}
    assert after[story["key"]]["status"] == "approved" and after[f"{story['key']}.1"]["status"] == "approved"
    assert after[story["key"]]["data"]["goal"] == "to book two rooms"
    assert after[story["key"]]["data"]["requirement_ids"] == story["data"]["requirement_ids"]
    data["acceptance_criteria"] = data["acceptance_criteria"][:1]
    assert (await client.http.patch(url, json={"data": data})).status_code == 422
    edits = await db.fetch("SELECT payload FROM interactions WHERE project_id = %s AND kind = 'human_edit' ORDER BY id", client.project)
    assert edits[1]["payload"]["before"]["goal"] == "to book a room"


async def test_other_users_cannot_edit_items(client, new_client):
    item = (await client.ready_backlog())[0]
    other = await new_client()
    assert (await other.http.patch(f"/api/items/{item['id']}", json={"status": "approved"})).status_code == 404


async def test_chat_delegates_to_the_agents(client):
    await client.upload()
    assert "requirements" in texts(await client.say("please analyse my file"))
    await client.say("skip")
    assert "backlog is ready" in texts(await client.say("please generate the backlog"))


async def test_item_without_requirement_is_left_out(client, model):
    def plan(text):
        out = fake_model.plan(text)
        out["enablers"].append({"title": "Unlinked", "description": "d", "requirement_ids": [], "guidelines": []})
        return out

    model.script["PlanOut"] = plan
    titles = [i["data"]["title"] for i in await client.ready_backlog()]
    assert "Set up hosting" in titles and "Unlinked" not in titles


async def test_forgotten_requirements_are_placed(client, model):
    """Seen with a small local model: it forgot the same requirements three times and the run failed."""
    def plan(text):
        out = fake_model.plan(text)
        out["epics"] = out["epics"][:1]
        return out

    def place(text):
        ids = [line.split()[0] for line in text.splitlines() if line.startswith("R-")]
        return {"placements": [{"requirement_id": i, "epic_number": 1} for i in ids]}

    model.script.update(PlanOut=plan, PlacementOut=[{"placements": []}, place])
    items = await client.ready_backlog()
    epic = next(i for i in items if i["type"] == "epic")
    needed = {r["id"] for r in (await client.get(f"/projects/{client.project}/analysis"))["analysis"]["requirements"]
              if r["kind"] == "functional"}
    assert len(needed) > 1 and set(epic["data"]["requirement_ids"]) == needed
    assert [kind for kind, _ in model.calls].count("PlacementOut") == 2


async def test_false_claims_never_reach_the_user(client, model):
    """Seen with a real model: it answered 'Saved' and 'Done' without calling any tool."""
    model.script["chat"] = lambda messages: AIMessage("Saved: two-week sprints.\n\nSources: 9 Invented")
    text = texts(await client.say("remember our sprints"))
    assert "no action was carried out" in text and "Invented" not in text

    def corrected(messages):
        if messages[-1].type == "tool":
            return AIMessage("It is saved.")
        if "No tool was called" in str(messages[-1].content):
            assert str(messages[-1].content).endswith("My last message: remember our sprints")
            return AIMessage("", tool_calls=[{"name": "remember", "args": {"scope": "user", "text": "Sprints"}, "id": "c1"}])
        return AIMessage("Got it.")

    model.script["chat"] = corrected
    assert "no action" not in texts(await client.say("remember our sprints"))
    assert [m["text"] for m in await client.get(f"/projects/{client.project}/memories")] == ["Sprints"]


async def test_chat_cannot_replace_work_or_start_unasked_steps(client, model):
    before = await client.ready_backlog()
    for words in ("please analyse again", "please generate again"):
        assert "press the button" in texts(await client.say(words))
    assert await client.backlog() == before


async def test_tool_answers_are_not_rephrased(client, model):
    """Seen with a real model: the expert's 'No' became 'Yes', and an analysis was started without being asked."""
    await client.upload()
    model.script["AnswerWithSources"] = {"found": True, "answer": "No, it is not possible.", "sources": ["C1"]}

    def distort(messages):
        if messages[-1].type == "tool":
            return AIMessage("Yes!", tool_calls=[{"name": "start_analysis", "args": {}, "id": "c2"}])
        return AIMessage("", tool_calls=[{"name": "task", "id": "c1", "args": {
            "description": "Can I pay online?", "subagent_type": "spec-expert"}}])

    model.script["chat"] = distort
    text = texts(await client.say("Can I pay online?"))
    assert text.startswith("No, it is not possible.") and "Yes" not in text and "Sources: " in text
    assert not [kind for kind, _ in model.calls if kind == "ProfileOut"], "no analysis was started"
