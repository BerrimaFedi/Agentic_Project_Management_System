"""Chat orchestrator built with Deep Agents. It delegates by choosing the next step of the thread graph."""
import json
import re
from collections import Counter
from collections.abc import Awaitable, Callable, Sequence
from functools import partial
from typing import Annotated, Any, Literal, NotRequired

from deepagents import (
    DeepAgentState,
    GeneralPurposeSubagentProfile,
    HarnessProfile,
    create_deep_agent,
    register_harness_profile,
)
from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_core.tools import InjectedToolCallId, tool
from langgraph.types import Command

from app import db, memory, projects
from app.agents import editing
from app.agents.expert import SOURCES, SPEC_EXPERT
from app.agents.schemas import SummaryOut
from app.context import get_context
from app.interactions import record
from app.llm import QuotaExhausted, estimate_tokens, guarded, model_factory, models_for, record_call, structured
from app.logs import log
from app.prompts import prompt
from app.security import fence


class OrchestratorState(DeepAgentState):
    next_action: NotRequired[str]


def _delegate(action: str, call_id: str) -> Command[Any]:
    return Command(update={"next_action": action, "messages": [
        ToolMessage(f"The {action} step starts now.", tool_call_id=call_id)]})


async def _redo(step: str, button: str) -> str | None:
    """A model must not replace existing work on a misunderstanding: only the button does that."""
    if await projects.backlog(str(get_context().project_id)):
        return f"This project already has a backlog, so I did not start {step}. To redo it, press the button '{button}'."
    return None


@tool(return_direct=True)
async def start_analysis(tool_call_id: Annotated[str, InjectedToolCallId]) -> Command[Any] | str:
    """Analyse the uploaded specification: requirements, critic review and clarification questions."""
    return await _redo("a new analysis", "Analyse specification") or _delegate("analyse", tool_call_id)


@tool(return_direct=True)
async def generate_backlog(tool_call_id: Annotated[str, InjectedToolCallId]) -> Command[Any] | str:
    """Write the product backlog from the analysis and the client's answers."""
    return await _redo("a new generation", "Generate backlog") or _delegate("generate", tool_call_id)


@tool(return_direct=True)
def request_publication(tool_call_id: Annotated[str, InjectedToolCallId]) -> Command[Any]:
    """Prepare the ticket preview. Nothing is published until the user approves it in the interface."""
    return _delegate("publish", tool_call_id)


@tool
async def project_status() -> str:
    """Documents, number of requirements, open questions and backlog titles of this project."""
    project_id = str(get_context().project_id)
    analysis = await projects.latest_analysis(project_id)
    items = await projects.backlog(project_id)
    documents = await db.fetch("SELECT filename FROM documents WHERE project_id = %s", project_id)
    return fence(json.dumps({
        "documents": [d["filename"] for d in documents],
        "summary": analysis.summary[:500] if analysis else None,
        "requirements": len(analysis.requirements) if analysis else 0,
        "open_questions": [c["key"] for c in await projects.clarifications(project_id) if not c["answer"]],
        "backlog_counts": dict(Counter(i["type"] for i in items)),
        "backlog": [f"{i['key']} {i['data']['title']} ({i['status']})" for i in items if i["type"] != "subtask"][:40],
    }, ensure_ascii=False))


@tool
async def remember(scope: Literal["user", "project"], text: str) -> str:
    """Save a lasting preference of the user (scope user) or a fact about this project (scope project)."""
    await memory.remember(scope, text)
    return f"Saved: {text}"


@tool
async def change_stories(change: Literal["split", "merge", "rewrite"], keys: list[str], instruction: str) -> str:
    """Split one story, merge several, or rewrite one as the user wishes. keys are like S4."""
    try:
        return await editing.change_stories(change, keys, instruction)
    except editing.EditError as exc:
        return f"Not done: {exc}"


TOOLS = [change_stories, start_analysis, generate_backlog, request_publication, project_status, remember]
# Deep Agents also adds file tools. They are useless here and cost about 2,000 tokens per call.
_ALLOWED = {t.name for t in TOOLS} | {"write_todos", "task"}
_FINAL = {"remember", "change_stories", "task"}  # their answer goes to the user as it is
# The built-in general sub-agent would bypass our pacing and records: only our own expert is offered.
for _provider in ("groq", "ollama", "openai", "anthropic"):
    register_harness_profile(_provider, HarnessProfile(
        general_purpose_subagent=GeneralPurposeSubagentProfile(enabled=False)))

KEEP_MESSAGES = 6
SUMMARY_TOKENS = 2000


def needs_summary(messages: Sequence[BaseMessage]) -> bool:
    return len(messages) > KEEP_MESSAGES and sum(estimate_tokens(str(m.text)) for m in messages) > SUMMARY_TOKENS


async def summarise(previous: str, messages: Sequence[BaseMessage]) -> str:
    """Condense old messages so that prompts stay within the model's limit (MEM-4)."""
    text = "\n".join(f"{'User' if m.type == 'human' else 'Assistant'}: {str(m.text)[:1500]}" for m in messages)
    out = await structured("critic", SummaryOut, prompt("summary"),
                           f"Earlier summary:\n{fence(previous or 'none')}\n\nMessages:\n{fence(text[-12000:])}")
    return out.summary


def _finished_work(messages: Sequence[BaseMessage]) -> str:
    """The answers of the tools that just ran, word for word, or "" when the model must continue.

    Seen live when the model was asked to rephrase them: the expert's "No" became "Yes", and unasked steps were started.
    """
    last = next((i for i, m in enumerate(reversed(messages)) if not isinstance(m, ToolMessage)), len(messages))
    results = [m for m in messages[len(messages) - last:] if isinstance(m, ToolMessage)]
    if any(m.name not in _FINAL for m in results):
        return ""
    return "\n\n".join(str(m.text) for m in results)


class Guard(AgentMiddleware[Any, Any, Any]):
    """Pacing, model fallback, usage records and tool logging for the orchestrator."""

    async def awrap_model_call(self, request: ModelRequest[Any],
                               handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]]) -> Any:
        finished = _finished_work(request.messages)
        if finished:
            return ModelResponse(result=[AIMessage(finished)])
        tools = [t for t in request.tools if getattr(t, "name", "") in _ALLOWED]
        text = str(request.system_message) + "".join(str(m.content) for m in request.messages)
        size = estimate_tokens(text) + 150 * len(tools) + 1500
        names = models_for("orchestrator")
        for name in names:
            changed = request.override(model=model_factory(name), tools=tools)
            try:
                response, latency = await guarded(name, size, partial(handler, changed), lambda r: r.result[-1])
            except QuotaExhausted:
                if name == names[-1]:
                    raise
                continue
            await record_call("orchestrator", name, latency, response.result[-1])
            return response

    async def awrap_tool_call(self, request: Any, handler: Callable[[Any], Awaitable[Any]]) -> Any:
        call = request.tool_call
        await record("tool_call", tool=call["name"], arguments=call["args"])
        result = await handler(request)
        await record("tool_result", tool=call["name"], result=str(getattr(result, "content", result))[:2000])
        return result


async def chat(history: Sequence[BaseMessage], summary: str = "") -> tuple[str, str | None]:
    """One orchestrator turn: its answer and the step it delegated to, if any."""
    facts = await memory.recall()
    system = prompt("orchestrator")
    if facts:
        system += "\n\nWhat you remember about this user and project:\n" + "\n".join(f"- {f}" for f in facts)
    if summary:
        system += f"\n\nSummary of the earlier conversation:\n{fence(summary)}"
    agent = create_deep_agent(model=model_factory(models_for("orchestrator")[0]), tools=TOOLS, system_prompt=system,
                              middleware=[Guard()], subagents=[SPEC_EXPERT], state_schema=OrchestratorState)
    turn: Any = {"messages": list(history)}
    result = await agent.ainvoke(turn)
    text, outcomes = _reply(result, len(history))
    request = str(history[-1].text) if history else ""
    ordered = bool(_ORDER.search(request))
    if not outcomes and (ordered or _CLAIM.search(text)):
        # A model may say "Done" without calling any tool. It gets one chance to really do the work.
        log("unsupported_claim", level=30)
        turn = {"messages": [*history, AIMessage(text), HumanMessage(_CORRECTION + request[:2000])]}
        result = await agent.ainvoke(turn)
        text, outcomes = _reply(result, len(history) + 2)
        if not outcomes and (ordered or _CLAIM.search(text)):
            text = f"{text.split(SOURCES)[0].rstrip()}\n\n{NOTHING_DONE}"
    if not text and outcomes and not result.get("next_action"):
        text = outcomes[-1][1]  # a step that refused to start explains why
    return text, result.get("next_action")


# Orders that need a tool, at the start of the message ("Please split story 4").
_ORDER = re.compile(r"^\W*(please |svp |peux-tu |can you )?(remember|split|merge|rewrite|retiens|souviens|divise|découpe|"
                    r"fusionne|réécri)", re.IGNORECASE)
_CLAIM = re.compile(
    r"\b(done|saved|noted|remembered|merged|split|rewritten|updated|created|published|"
    r"the specification (says|mentions|does)|fait|enregistrée?s?|noté|fusionnée?s?|divisée?s?|réécrite?s?|"
    r"mise? à jour|créée?s?|publiée?s?)\b|" + SOURCES, re.IGNORECASE)
# Only the last request is repeated: a vaguer message made the model carry out earlier orders a second time.
_CORRECTION = (
    "No tool was called for my last message. My earlier requests are finished: do not repeat them. If the message below asks"
    " for work, a change, something to remember or a fact of the specification, call the one right tool for it. Otherwise"
    " answer it without claiming that anything was done or looked up.\n\nMy last message: ")
NOTHING_DONE = "Note: no action was carried out and the specification was not consulted for this answer."


def _reply(result: Any, start: int) -> tuple[str, list[tuple[str, str]]]:
    """Final text of a turn, and (tool, answer) for each tool that really ran. A to-do list is not work done."""
    new = result["messages"][start:]
    text = str(new[-1].text) if new and isinstance(new[-1], AIMessage) else ""
    return text, [(str(m.name), str(m.text)) for m in new
                  if isinstance(m, ToolMessage) and m.name != "write_todos"]
