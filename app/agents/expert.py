"""Specification expert: answers questions with citations checked by code (ANA-5). A Deep Agents sub-agent."""
from typing import Any

from deepagents import CompiledSubAgent
from langchain_core.messages import AIMessage
from langgraph.graph import END, START, MessagesState, StateGraph

from app.agents.analyst import refs_of, render
from app.agents.schemas import AnswerWithSources
from app.context import get_context
from app.llm import structured
from app.prompts import prompt
from app.rag.index import search_specification
from app.security import fence

SOURCES = "Sources: "


async def answer(question: str) -> str:
    refs = refs_of(await search_specification(question, str(get_context().project_id), limit=5))
    if not refs:
        return "No specification has been uploaded yet."

    def check(o: AnswerWithSources) -> list[str]:
        errors = [f"source {s} does not exist" for s in o.sources if s.strip("[] ") not in refs]
        return errors + (["cite at least one source"] if o.found and not o.sources else [])

    out = await structured("critic", AnswerWithSources, prompt("expert"),
                           f"Specification:\n{fence(render(refs))}\n\nQuestion:\n{fence(question)}", check=check)
    if not out.found:
        return "The specification does not say this."
    sections = dict.fromkeys(refs[s.strip("[] ")].section for s in out.sources)
    return f"{out.answer}\n\n{SOURCES}{'; '.join(sections)}"


async def _node(state: MessagesState) -> dict[str, Any]:
    return {"messages": [AIMessage(await answer(str(state["messages"][-1].text)))]}


_graph = StateGraph(MessagesState)
_graph.add_node("expert", _node)
_graph.add_edge(START, "expert")
_graph.add_edge("expert", END)

SPEC_EXPERT: CompiledSubAgent = {
    "name": "spec-expert",
    "description": "Answers one question about the content of the uploaded specification and cites its sections.",
    "runnable": _graph.compile(),
}
