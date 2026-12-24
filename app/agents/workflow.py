"""The graph behind every thread. Each node is checkpointed, so a thread survives a restart (MEM-2).

chat ─┬─> extract (one node run per part) -> critic <-> refine -> save_analysis -> clarify* -> answers
      ├─> plan -> stories (one node run per epic) -> quality_gate <-> rewrite (once) -> save_backlog
      └─> preview -> approval* -> publish
* waits for the user (LangGraph interrupt)
"""
import re
from typing import Annotated, Any, Literal, TypedDict

from langchain_core.messages import AIMessage, AnyMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph, add_messages
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import interrupt

from app import memory, projects
from app.agents import analyst, backlog, orchestrator, quality, ticketing
from app.agents.schemas import Analysis, AnswersOut, Item, Problem
from app.config import get_settings
from app.context import get_context
from app.interactions import record
from app.llm import structured
from app.logs import log
from app.prompts import prompt
from app.rag.index import project_chunks
from app.security import fence

Action = Literal["chat", "analyse", "generate", "publish"]
SKIP = re.compile(r"^\s*(skip|passer|ignorer)\b", re.IGNORECASE)


class State(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add_messages]
    action: str
    analysis: dict[str, Any]
    part: int
    parts: int
    problems: list[dict[str, Any]]
    items: list[dict[str, Any]]
    epic: int
    rewritten: bool
    tickets: list[dict[str, Any]]
    approved: bool
    reply: str
    summary: str
    summarised: int


def _project() -> str:
    project_id = get_context().project_id
    assert project_id
    return project_id


def progress(text: str) -> None:
    """Shown live in the interface."""
    get_stream_writer()({"type": "progress", "text": text})
    log("progress", step=text)


async def say(text: str) -> dict[str, Any]:
    interaction = await record("agent_message", text=text)
    return {"messages": [AIMessage(text, id=f"i{interaction}")]}


async def chat(state: State) -> dict[str, Any]:
    messages, summary, done = state["messages"], state.get("summary", ""), state.get("summarised", 0)
    if orchestrator.needs_summary(messages[done:]):
        # Old messages stay in the state and in the interface; only the prompt gets shorter (MEM-4).
        end = len(messages) - orchestrator.KEEP_MESSAGES
        summary, done = await orchestrator.summarise(summary, messages[done:end]), end
    text, action = await orchestrator.chat(messages[done:], summary)
    memo = {"summary": summary, "summarised": done}
    if action:
        return {"action": action, **memo}
    return {"action": "", **memo, **await say(text or "I have nothing to add.")}


# --- Analysis ---------------------------------------------------------------------------------------------

async def extract(state: State) -> dict[str, Any]:
    chunks = await project_chunks(_project())
    if not chunks:
        return {"action": "stop", **await say("Upload a specification first (PDF, DOCX or Markdown).")}
    part = state.get("part", 0) if state["action"] == "extracting" else 0
    parts = len(analyst.batches(analyst.refs_of(chunks)))
    progress(f"Analyst: reading part {part + 1} of {parts}")
    current = Analysis.model_validate(state["analysis"]) if part else Analysis()
    result = await analyst.extract(chunks, part, current, await projects.language(_project()))
    return {"action": "extracting", "analysis": result.model_dump(), "part": part + 1, "parts": parts, "problems": []}


def after_extract(state: State) -> str:
    if state["action"] == "stop":
        return END
    return "extract" if state["part"] < state["parts"] else "critic"


async def critic(state: State) -> dict[str, Any]:
    analysis = Analysis.model_validate(state["analysis"])
    analysis.iterations += 1
    progress(f"Critic: review {analysis.iterations} of at most {get_settings().critic_max_iterations}")
    analysis.checklist, problems = await analyst.critique(
        await project_chunks(_project()), analysis, await projects.language(_project()))
    await record("output", type="critique", iteration=analysis.iterations, problems=[p.model_dump() for p in problems],
                 checklist=[c.model_dump() for c in analysis.checklist])
    return {"analysis": analysis.model_dump(), "problems": [p.model_dump() for p in problems]}


def after_critic(state: State) -> str:
    limit = get_settings().critic_max_iterations
    return "refine" if state["problems"] and state["analysis"]["iterations"] < limit else "save_analysis"


async def refine(state: State) -> dict[str, Any]:
    problems = [Problem.model_validate(p) for p in state["problems"]]
    progress(f"Analyst: correcting {len(problems)} remark(s) from the Critic")
    result = await analyst.refine(await project_chunks(_project()), Analysis.model_validate(state["analysis"]),
                                  problems, await projects.language(_project()))
    return {"analysis": result.model_dump()}


async def save_analysis(state: State) -> dict[str, Any]:
    analysis = Analysis.model_validate(state["analysis"])
    await projects.save_analysis(_project(), analysis)
    await record("output", type="analysis", analysis=analysis.model_dump())
    text = f"I found {len(analysis.requirements)} requirements (reviewed {analysis.iterations} time(s) by the Critic)."
    if not analysis.issues:
        return await say(text + " Nothing needs clarification: you can generate the backlog.")
    questions = "\n".join(f"- **{q.key}** ({', '.join(q.sections)}): {q.question}" for q in analysis.issues)
    return await say(f"{text}\n\nPlease answer these questions, for example `Q1: your answer`. "
                     f"Write `skip` to leave the rest open.\n\n{questions}")


async def clarify(state: State) -> dict[str, Any]:
    open_questions = [q for q in await projects.clarifications(_project()) if not q["answer"]]
    reply = interrupt({"type": "clarification", "questions": [
        {k: q[k] for k in ("key", "kind", "question", "sections")} for q in open_questions]})
    return {"reply": str(reply)}


def split_answers(reply: str, keys: set[str]) -> dict[str, str]:
    """Read 'Q1: text' answers without calling a model."""
    found = re.findall(r"\b(Q\d+)\s*[:=)\-]\s*(.*?)(?=(?:\s|^)Q\d+\s*[:=)\-]|\Z)", reply, re.DOTALL)
    return {key: text.strip() for key, text in found if key in keys and text.strip() and not SKIP.match(text)}


async def answers(state: State) -> dict[str, Any]:
    questions = {q["key"]: q["question"] for q in await projects.clarifications(_project()) if not q["answer"]}
    reply = state["reply"]
    skip = bool(SKIP.match(reply)) or bool(re.search(r"(^|\n)\s*skip\s*$", reply, re.IGNORECASE))
    given = split_answers(reply, set(questions))
    if not given and not SKIP.match(reply):
        listing = "\n".join(f"{k}: {q}" for k, q in questions.items())
        out = await structured("critic", AnswersOut, prompt("answers"),
                               f"Questions:\n{fence(listing)}\n\nClient's message:\n{fence(reply)}",
                               check=lambda o: [f"unknown key {a.key}" for a in o.answers if a.key not in questions])
        given = {a.key: a.answer for a in out.answers if a.answer.strip()}
    await projects.save_answers(_project(), given)
    left = [k for k in questions if k not in given]
    text = f"Recorded {len(given)} answer(s)." if given else "No answer recorded."
    if left and not skip:
        return {"reply": "more", **await say(f"{text} Still open: {', '.join(left)}. Answer them or write `skip`.")}
    if left:
        text += f" Left open: {', '.join(left)}."
    return {"reply": "", **await say(text + " You can now generate the backlog.")}


# --- Backlog ----------------------------------------------------------------------------------------------

async def _generation_context() -> tuple[Analysis | None, list[tuple[str, str]], list[str], list[str]]:
    analysis = await projects.latest_analysis(_project())
    asked = await projects.clarifications(_project())
    return (analysis, [(q["question"], q["answer"]) for q in asked if q["answer"]],
            [q["question"] for q in asked if not q["answer"]], await memory.recall())


async def plan(state: State) -> dict[str, Any]:
    analysis, given, still_open, facts = await _generation_context()
    if not analysis:
        return {"action": "stop", **await say("Run the analysis first.")}
    if await projects.has_published_tickets(_project()):
        return {"action": "stop", **await say(
            "This backlog already has published tickets. Edit its items instead, or start a new project.")}
    progress("Backlog Generator: planning epics, enablers and spikes")
    items = await backlog.plan(analysis, given, still_open, facts, await projects.language(_project()))
    return {"items": [i.model_dump() for i in items], "epic": 0, "rewritten": False}


def _epics(state: State) -> list[Item]:
    return [Item.model_validate(i) for i in state["items"] if i["type"] == "epic"]


async def stories(state: State) -> dict[str, Any]:
    epics, index = _epics(state), state["epic"]
    progress(f"Backlog Generator: writing stories for epic {index + 1} of {len(epics)}")
    analysis, given, _, facts = await _generation_context()
    assert analysis
    first = 1 + sum(i["type"] == "story" for i in state["items"])
    new = await backlog.stories(epics[index], first, analysis, given, facts, await projects.language(_project()))
    return {"items": state["items"] + [i.model_dump() for i in new], "epic": index + 1}


REVIEW_SIZE = 8


async def quality_gate(state: State) -> dict[str, Any]:
    """Check the stories not reviewed yet, a few per call."""
    items = [Item.model_validate(i) for i in state["items"]]
    todo = [i for i in items if i.type == "story" and i.data.quality is None]
    progress(f"Critic: checking {len(todo)} stories against INVEST and the Definition of Ready")
    result = await quality.review(todo[:REVIEW_SIZE], await projects.language(_project()))
    for item in todo[:REVIEW_SIZE]:
        item.data.quality = result[item.key]
    return {"items": [i.model_dump() for i in items]}


def _failing(state: State) -> list[Item]:
    return [i for i in map(Item.model_validate, state["items"])
            if i.type == "story" and i.data.quality and i.data.quality.problems]


def after_quality(state: State) -> str:
    if any(i["type"] == "story" and not i["data"]["quality"] for i in state["items"]):
        return "quality_gate"
    return "rewrite" if _failing(state) and not state.get("rewritten") else "save_backlog"


async def rewrite(state: State) -> dict[str, Any]:
    """One correction round. What still fails afterwards is flagged for the user."""
    failing = _failing(state)[:quality.MAX_REWRITES]
    progress(f"Backlog Generator: rewriting {len(failing)} stories that failed the quality gate")
    analysis, *_ = await _generation_context()
    assert analysis
    fixed = await quality.rewrite(failing, analysis, await projects.language(_project()))
    items: list[dict[str, Any]] = []
    for item in state["items"]:
        if item["key"] in fixed:
            items += [i.model_dump() for i in fixed[item["key"]]]
        elif item["parent_key"] not in fixed:
            items.append(item)
    return {"items": items, "rewritten": True}


async def save_backlog(state: State) -> dict[str, Any]:
    items = [Item.model_validate(i) for i in state["items"]]
    await projects.replace_backlog(_project(), items)
    await record("output", type="backlog", items=state["items"])
    count = {t: sum(i.type == t for i in items) for t in ("epic", "story", "subtask", "enabler", "spike")}
    flagged = [i.key for i in _failing(state)]
    warning = f" Flagged by the quality gate: {', '.join(flagged)}." if flagged else ""
    points = sum(i.data.points or 0 for i in items)
    return {"items": [], **await say(
        f"The backlog is ready ({points} points): {count['epic']} epics, {count['story']} stories,"
        f" {count['subtask']} sub-tasks, {count['enabler']} enablers and {count['spike']} spikes.{warning}"
        " Review it in the Backlog tab, approve what you want to publish, then ask for the publication.")}


# --- Publication ------------------------------------------------------------------------------------------

async def preview(state: State) -> dict[str, Any]:
    tickets = await ticketing.pending_tickets(_project(), await projects.backlog(_project()))
    if not tickets:
        return {"action": "stop", **await say("Nothing to publish: no approved item is new or changed.")}
    return {"tickets": ticketing.to_json(tickets), "approved": False}


async def approval(state: State) -> dict[str, Any]:
    decision = interrupt({"type": "approval", "repository": get_settings().github_repo, "tickets": state["tickets"]})
    return {"approved": isinstance(decision, dict) and decision.get("approved") is True}


async def publish(state: State) -> dict[str, Any]:
    """Publishes exactly the tickets that were shown, whatever changed in the backlog since."""
    if not state.get("approved"):
        return {"tickets": [], **await say("Publication cancelled. No ticket was created or changed.")}
    tickets = [ticketing.Ticket.model_validate(t) for t in state["tickets"]]
    lines: list[str] = []

    def done(ticket: ticketing.Ticket, number: int, url: str) -> None:
        verb = {"create": "created", "update": "updated", "close": "closed"}[ticket.action]
        lines.append(f"- [#{number}]({url}) {verb}: {ticket.title}")
        progress(f"Ticketing: {len(lines)} of {len(tickets)} done")

    try:
        await ticketing.publish(tickets, done)
    except ticketing.PublishError as exc:
        await record("error", step="publish", message=str(exc))
        before = f"\n\nDone before the error:\n{chr(10).join(lines)}" if lines else ""
        return {"tickets": [], "approved": False, **await say(f"Publication stopped: {exc}{before}")}
    return {"tickets": [], "approved": False, **await say(f"Published {len(lines)} ticket(s):\n" + "\n".join(lines))}


def route(state: State) -> str:
    return {"analyse": "extract", "generate": "plan", "publish": "preview", "chat": "chat"}.get(state["action"], END)


def build_graph(checkpointer: BaseCheckpointSaver[Any]) -> CompiledStateGraph[Any, Any, Any, Any]:
    graph = StateGraph(State)
    for node in (chat, extract, critic, refine, save_analysis, clarify, answers, plan, stories, quality_gate, rewrite,
                 save_backlog,                 preview, approval, publish):
        graph.add_node(node.__name__, node)
    targets = ["chat", "extract", "plan", "preview", END]
    graph.add_conditional_edges(START, route, targets)
    graph.add_conditional_edges("chat", route, targets)
    graph.add_conditional_edges("extract", after_extract, ["extract", "critic", END])
    graph.add_conditional_edges("critic", after_critic, ["refine", "save_analysis"])
    graph.add_edge("refine", "critic")
    graph.add_conditional_edges("save_analysis", lambda s: "clarify" if s["analysis"]["issues"] else END, ["clarify", END])
    graph.add_edge("clarify", "answers")
    graph.add_conditional_edges("answers", lambda s: "clarify" if s["reply"] == "more" else END, ["clarify", END])
    graph.add_conditional_edges("plan", lambda s: END if s["action"] == "stop" else "stories", ["stories", END])
    graph.add_conditional_edges("stories", lambda s: "stories" if s["epic"] < len(_epics(s)) else "quality_gate",
                                ["stories", "quality_gate"])
    graph.add_conditional_edges("quality_gate", after_quality, ["quality_gate", "rewrite", "save_backlog"])
    graph.add_edge("rewrite", "quality_gate")
    graph.add_edge("save_backlog", END)
    graph.add_conditional_edges("preview", lambda s: END if s["action"] == "stop" else "approval", ["approval", END])
    graph.add_edge("approval", "publish")
    graph.add_edge("publish", END)
    return graph.compile(checkpointer=checkpointer)
