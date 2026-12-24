"""Chat orchestrator built with Deep Agents. It delegates by choosing the next step of the thread graph."""
import json
import time
from collections.abc import Awaitable, Callable, Sequence
from typing import Annotated, Any, Literal, NotRequired

from deepagents import DeepAgentState, create_deep_agent
from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_core.tools import InjectedToolCallId, tool
from langgraph.types import Command

from app import db, memory, projects
from app.context import get_context
from app.interactions import record
from app.llm import QuotaExhausted, estimate_tokens, guarded, model_factory, models_for, record_call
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


TOOLS = [start_analysis, generate_backlog, request_publication, project_status, remember]
# Deep Agents also adds file tools. They are useless here and cost about 2,000 tokens per call.
_ALLOWED = {t.name for t in TOOLS} | {"write_todos"}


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
            started = time.monotonic()
            try:
                response = await guarded(name, size, lambda r=changed: handler(r))  # type: ignore[misc]
            except QuotaExhausted:
                if name == names[-1]:
                    raise
                continue
            await record_call("orchestrator", name, started, response.result[-1])
            return response

    async def awrap_tool_call(self, request: Any, handler: Callable[[Any], Awaitable[Any]]) -> Any:
        call = request.tool_call
        await record("tool_call", tool=call["name"], arguments=call["args"])
        result = await handler(request)
        await record("tool_result", tool=call["name"], result=str(getattr(result, "content", result))[:2000])
        return result


async def chat(history: Sequence[BaseMessage]) -> tuple[str, str | None]:
    """One orchestrator turn: its answer and the step it delegated to, if any."""
    facts = await memory.recall()
    system = prompt("orchestrator")
    if facts:
        system += "\n\nWhat you remember about this user and project:\n" + "\n".join(f"- {f}" for f in facts)
    agent = create_deep_agent(model=model_factory(models_for("orchestrator")[0]), tools=TOOLS, system_prompt=system,
                              middleware=[Guard()], state_schema=OrchestratorState)
    turn: Any = {"messages": list(history[-12:])}
    result = await agent.ainvoke(turn)
    last = result["messages"][-1]
    text = str(last.text) if isinstance(last, AIMessage) else ""
    return text, result.get("next_action")
