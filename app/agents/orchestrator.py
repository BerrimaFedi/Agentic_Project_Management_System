"""Chat orchestrator built with Deep Agents. It delegates by choosing the next step of the thread graph."""
import json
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
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_core.tools import InjectedToolCallId, tool
from langgraph.types import Command

from app import db, memory, projects
from app.agents import editing
from app.agents.expert import SOURCES, SPEC_EXPERT
from app.agents.schemas import SummaryOut
from app.context import get_context
from app.interactions import record
from app.llm import QuotaExhausted, estimate_tokens, guarded, model_factory, models_for, record_call, structured
from app.prompts import prompt
from app.security import fence


class OrchestratorState(DeepAgentState):
    next_action: NotRequired[str]


def _delegate(action: str, call_id: str) -> Command[Any]:
    return Command(update={"next_action": action, "messages": [
        ToolMessage(f"The {action} step starts now.", tool_call_id=call_id)]})


@tool(return_direct=True)
def start_analysis(tool_call_id: Annotated[str, InjectedToolCallId]) -> Command[Any]:
    """Analyse the uploaded specification: requirements, critic review and clarification questions."""
    return _delegate("analyse", tool_call_id)


@tool(return_direct=True)
def generate_backlog(tool_call_id: Annotated[str, InjectedToolCallId]) -> Command[Any]:
    """Write the product backlog from the analysis and the client's answers."""
    return _delegate("generate", tool_call_id)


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
        "backlog": [f"{i['key']} {i['data']['title']} ({i['status']})" for i in items if i["type"] != "subtask"][:40],
    }, ensure_ascii=False))


@tool
async def remember(scope: Literal["user", "project"], text: str) -> str:
    """Save a lasting preference of the user (scope user) or a fact about this project (scope project)."""
    await memory.remember(scope, text)
    return "Saved."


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


class Guard(AgentMiddleware[Any, Any, Any]):
    """Pacing, model fallback, usage records and tool logging for the orchestrator."""

    async def awrap_model_call(self, request: ModelRequest[Any],
                               handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]]) -> Any:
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
    last = result["messages"][-1]
    text = str(last.text) if isinstance(last, AIMessage) else ""
    # The orchestrator may rephrase the expert's answer, but the citations always reach the user.
    cited = [str(m.text).split(SOURCES, 1)[1] for m in result["messages"]
             if isinstance(m, ToolMessage) and SOURCES in str(m.text)]
    if cited and SOURCES not in text:
        text += f"\n\n{SOURCES}{'; '.join(dict.fromkeys(cited))}"
    return text, result.get("next_action")
