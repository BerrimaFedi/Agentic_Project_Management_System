"""UI-3, ANA-5, RAG-3, RAG-4, ING-3, OBS-3, MEM-4, MEM-5."""
from langchain_core.messages import AIMessage
from langchain_groq import ChatGroq

from app.agents.expert import SPEC_EXPERT
from app.agents.orchestrator import TOOLS, Guard, create_deep_agent
from app.agents.schemas import french_sentence
from app.config import get_settings
from app.rag.index import MODES, detect_language, rank, search_specification
from tests.conftest import texts

FRENCH = "# Cahier des charges\n## 1 Contexte\nL'association gère les salles et les membres réservent une salle pour une date."


def ask_expert(messages):
    if messages[-1].type == "tool":
        return AIMessage("The blue room costs twenty euros.")
    return AIMessage("", tool_calls=[{"name": "task", "id": "1", "args": {
        "description": "What does the blue room cost?", "subagent_type": "spec-expert"}}])


async def test_threads_are_renamed_archived_and_resumed(client):
    await client.say("hello")
    url = f"/api/threads/{client.thread}"
    assert (await client.http.patch(url, json={"title": "Planning"})).status_code == 204
    assert (await client.get(f"/threads?project_id={client.project}"))[0]["title"] == "Planning"
    await client.http.patch(url, json={"archived": True})
    assert await client.get(f"/threads?project_id={client.project}") == []
    assert len(await client.get(f"/threads?project_id={client.project}&archived=true")) == 1
    await client.http.patch(url, json={"archived": False})
    assert len((await client.get(f"/threads/{client.thread}"))["messages"]) == 2


async def test_threads_of_others_cannot_be_changed(client, new_client):
    other = await new_client()
    assert (await other.http.patch(f"/api/threads/{client.thread}", json={"title": "x"})).status_code == 404


async def test_question_is_answered_with_cited_sections(client, model):
    await client.upload()
    model.script["chat"] = ask_expert
    text = texts(await client.say("How much is the blue room?"))
    assert text.startswith("Twenty euros.") and "Sources: " in text
    first = (await search_specification("What does the blue room cost?", client.project))[0]
    assert first.section in text, "the cited section is a real one, added even if the orchestrator forgets it"
    prompt = next(t for k, t in model.calls if k == "AnswerWithSources")
    assert "20 EUR" in prompt


async def test_invented_citations_are_refused(client, model):
    await client.upload()
    model.script["chat"] = ask_expert
    model.script["AnswerWithSources"] = [{"found": True, "answer": "x", "sources": ["C42"]},
                                         {"found": False, "answer": "", "sources": []}]
    await client.say("How much?")
    assert "source C42 does not exist" in [t for k, t in model.calls if k == "AnswerWithSources"][1]


def test_real_provider_gets_only_our_tools():
    seen = {}

    class Recorder(ChatGroq):
        def bind_tools(self, tools, **kwargs):
            seen.update({getattr(t, "name", ""): t.description for t in tools})
            return AIMessageRunnable()

    from langchain_core.runnables import RunnableLambda

    def AIMessageRunnable():  # noqa: N802
        return RunnableLambda(lambda _: AIMessage("ok"))

    import asyncio

    from app.agents import orchestrator

    async def run():
        fake = Recorder(model="m", api_key="x")
        original = orchestrator.model_factory, orchestrator.record_call

        async def no_record(*args, **kwargs):
            return None

        orchestrator.model_factory, orchestrator.record_call = lambda name: fake, no_record
        try:
            agent = create_deep_agent(model=fake, tools=TOOLS, middleware=[Guard()], subagents=[SPEC_EXPERT])
            await agent.ainvoke({"messages": [("user", "hi")]})
        finally:
            orchestrator.model_factory, orchestrator.record_call = original

    asyncio.run(run())
    assert set(seen) == {t.name for t in TOOLS} | {"task"}
    assert "spec-expert" in seen["task"] and "general-purpose:" not in seen["task"]


async def test_hybrid_search_finds_exact_words(client):
    await client.upload(data=b"# S\n## A\nThe reference code is ZX81.\n## B\nMembers book a room for a date.")
    for mode in ("keywords", "hybrid"):
        assert (await rank("what is ZX81", "specification", client.project, 1, MODES[mode]))[0].section == "A"
    assert await rank("& | ! ()", "specification", client.project, 1, MODES["keywords"]) == [], "operators are not executed"


async def test_guidelines_are_added_updated_and_removed_live(client, new_client, model):
    text = b"# House rules\n## Format\nEvery user story format persona goal benefit title starts with a pineapple."
    form = {"files": {"file": ("rules.md", text)}, "data": {"kind": "guideline"}}
    url = f"/api/projects/{client.project}/documents"
    assert (await client.http.post(url, **form)).json()["status"] == "indexed"
    await client.ready_backlog()
    assert any("pineapple" in t for k, t in model.calls if k == "StoriesOut")
    assert not any("pineapple" in t for k, t in model.calls if k == "ProfileOut" and "[C1] Section: Format" in t)
    model.calls.clear()
    other = await new_client()
    await other.ready_backlog()
    assert not any("pineapple" in str(t) for _, t in model.calls), "a project's own rules stay in the project"
    rules = next(d for d in await client.get(f"/projects/{client.project}/documents") if d["kind"] == "guideline")
    assert (await other.http.delete(f"{url}/{rules['id']}")).status_code == 404
    assert (await client.http.delete(f"{url}/{rules['id']}")).status_code == 204


async def test_shared_knowledge_base_is_reindexed_without_restart(client, tmp_path, monkeypatch):
    original = get_settings().kb_dir
    (tmp_path / "new.md").write_text("# New\n## Rule\nA fresh guideline.")
    monkeypatch.setattr(get_settings(), "kb_dir", str(tmp_path))
    assert (await client.http.post("/api/knowledge/reindex")).json() == [{"filename": "new.md", "status": "indexed"}]
    (tmp_path / "new.md").write_text("# New\n## Rule\nA changed guideline.")
    assert (await client.http.post("/api/knowledge/reindex")).json()[0]["status"] == "updated"
    monkeypatch.setattr(get_settings(), "kb_dir", original)
    assert len((await client.http.post("/api/knowledge/reindex")).json()) == 9


async def test_french_specification_and_backlog(client, model):
    assert detect_language(FRENCH) == "fr"
    await client.upload("cdc.md", FRENCH.encode())
    assert (await client.get(f"/projects/{client.project}/documents"))[0]["language"] == "fr"
    await client.http.patch(f"/api/projects/{client.project}", json={"language": "fr"})
    await client.act("analyse")
    await client.say("passer")
    await client.act("generate")
    assert all("Write in French" in t for k, t in model.calls if k in ("ProfileOut", "PlanOut", "StoriesOut"))
    story = next(i for i in await client.backlog() if i["type"] == "story")
    assert story["data"]["sentence"].startswith("En tant que Member, je veux ")


async def test_metrics_are_measured_per_user(client, new_client, model):
    await client.upload()
    await client.act("analyse")
    model.script["ReviewOut"] = [RuntimeError("down")]
    await client.say("skip")
    await client.act("generate")
    usage = await client.get("/usage")
    analyst = next(a for a in usage["agents"] if a["agent"] == "analyst")
    assert analyst["calls"] == 2 and analyst["input_tokens"] == 200
    steps = {s["name"]: s for s in usage["steps"]}
    assert steps["generate"]["errors"] == 1 and steps["analyse"]["errors"] == 0 and steps["analyse"]["average_ms"] > 0
    assert (await (await new_client()).get("/usage"))["runs"] == []


async def test_long_history_is_summarised(client, model):
    for i in range(6):
        await client.say(f"message number {i} " + "word " * 300)
    assert "SummaryOut" in [k for k, _ in model.calls]
    model.calls.clear()
    await client.say("hello")
    prompt = next(t for k, t in model.calls if k == "chat")
    assert "They talked about rooms." in prompt and "message number 0" not in prompt and "message number 5" in prompt
    assert len(prompt) < 14000
    assert len((await client.get(f"/threads/{client.thread}"))["messages"]) == 14, "the user still sees everything"


async def test_memories_are_listed_and_deleted_by_their_owner_only(client, new_client, model):
    await client.say("remember that I prefer short stories")
    url = f"/projects/{client.project}/memories"
    saved = await client.get(url)
    assert "short stories" in saved[0]["text"]
    other = await new_client()
    assert await other.get(f"/projects/{other.project}/memories") == []
    path = f"/memories/user/{saved[0]['id']}"
    assert (await other.http.delete(f"/api/projects/{other.project}{path}")).status_code == 404
    assert (await client.http.delete(f"/api/projects/{client.project}{path}")).status_code == 204
    assert await client.get(url) == []
    client.thread = (await client.http.post("/api/threads", json={"project_id": client.project})).json()["id"]
    model.calls.clear()
    await client.say("hello")
    assert not any("short stories" in str(t) for _, t in model.calls), "a deleted memory is no longer used"


def test_french_sentences_read_well():
    """Seen with a real model: 'afin de je suis sûr'."""
    assert french_sentence("Parent", "réserver un repas", "je suis sûr qu'il est prêt") == (
        "En tant que Parent, je veux réserver un repas, car ainsi je suis sûr qu'il est prêt.")
    assert french_sentence("Agent", "voir une alerte", "éviter un repas dangereux") == (
        "En tant qu'Agent, je veux voir une alerte afin d'éviter un repas dangereux.")
    assert "afin de lever un doute" in french_sentence("Parent", "voir le menu", "lever un doute")
