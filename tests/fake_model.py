"""Scripted chat model. Tests never call a real provider."""
import json
import re
from collections.abc import Callable
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from langchain_core.runnables import RunnableLambda

USAGE = {"input_tokens": 100, "output_tokens": 20, "total_tokens": 120}
Script = Callable[[str], Any]


def criterion(negative: bool = False) -> dict[str, Any]:
    return {"given": "a member", "when": "they book", "then": "it is refused" if negative else "it is saved",
            "negative": negative}


def profile(text: str) -> dict[str, Any]:
    refs = re.findall(r"^\[(C\d+)\]", text, re.MULTILINE)
    return {
        "summary": "A booking tool.", "goals": ["Book rooms"],
        "personas": [{"name": "Member", "description": "Books rooms"}],
        "requirements": [{"kind": "functional", "title": f"Need {r}", "description": "Something", "source": r}
                         for r in refs],
        "issues": [{"kind": "ambiguity", "problem": "Vague limit", "question": "How many bookings?",
                    "sources": [refs[0]]},
                   {"kind": "gap", "problem": "No roles", "question": "Who is admin?", "sources": [refs[0]]}],
    }


def critique(text: str) -> dict[str, Any]:
    items = ["coverage", "faithfulness", "classification", "atomicity", "contradictions", "gaps"]
    return {"checklist": {i: {"passed": True, "comment": "ok"} for i in items},
            "problems": [{"target": "R-001", "instruction": "Be more precise"}]}


def refine(text: str) -> dict[str, Any]:
    return {"add": [], "update": [{"id": "R-001", "kind": "functional", "title": "Refined need",
                                   "description": "Precise", "source": "C1"}], "remove": [], "add_issues": []}


def plan(text: str) -> dict[str, Any]:
    ids = sorted(set(re.findall(r"^(R-\d+) \[functional\]", text, re.MULTILINE)))
    half = max(1, len(ids) // 2)
    epics = [{"title": f"Epic {n}", "description": "d", "requirement_ids": part, "guidelines": ["G1", "G99"]}
             for n, part in enumerate([ids[:half], ids[half:]], 1) if part]
    return {"epics": epics,
            "enablers": [{"title": "Set up hosting", "description": "d", "requirement_ids": ids[:1], "guidelines": []}],
            "spikes": [{"title": "Study the calendar", "question": "Which API?", "requirement_ids": ids[:1],
                        "guidelines": []}]}


def stories(text: str) -> dict[str, Any]:
    ids = re.findall(r"^(R-\d+) \[", text, re.MULTILINE)
    return {"stories": [{
        "title": f"Story for {i}", "persona": "a Member", "goal": "I want to book a room",
        "benefit": "so that I can meet.", "requirement_ids": [i], "needs_negative_case": True,
        "acceptance_criteria": [criterion(), criterion(True)], "subtasks": ["Write the API", "Test it"],
        "points": 3, "points_reason": "Few rules", "priority": "must", "priority_reason": "The client asked",
        "guidelines": ["G1"]} for i in ids]}


def review(text: str) -> dict[str, Any]:
    return {"stories": [{"key": k, "problem": "", **dict.fromkeys(
        ("independent", "negotiable", "valuable", "estimable", "small", "testable"), True)}
        for k in re.findall(r"^\[(S\d+)\]", text, re.MULTILINE)]}


def rewrite(text: str) -> dict[str, Any]:
    found = re.findall(r"^\[(S\d+)\].*?requirements: ([^;]+);", text, re.MULTILINE | re.DOTALL)
    return {"stories": [{**stories("R-001 [")["stories"][0], "key": key, "title": f"Better {key}",
                         "requirement_ids": ids.split(", ")} for key, ids in found]}


DEFAULTS: dict[str, Script] = {
    "ProfileOut": profile, "CritiqueOut": critique, "RefineOut": refine, "PlanOut": plan, "StoriesOut": stories,
    "ReviewOut": review, "RewriteOut": rewrite,
    "AnswerWithSources": lambda _: {"found": True, "answer": "Twenty euros.", "sources": ["C1"]},
    "SummaryOut": lambda _: {"summary": "They talked about rooms."},
    "AnswersOut": lambda _: {"answers": [{"key": "Q1", "answer": "Three"}]},
}


class FakeModel(BaseChatModel):
    script: dict[str, Any] = {}
    calls: list[Any] = []

    @property
    def _llm_type(self) -> str:
        return "fake"

    def bind_tools(self, tools: Any, **_: Any) -> "FakeModel":
        self.calls.append(("tools", [getattr(t, "name", "") for t in tools]))
        return self

    def with_structured_output(self, schema: Any, **_: Any) -> Any:
        def answer(messages: list[BaseMessage]) -> dict[str, Any]:
            text = "\n".join(str(m.content) for m in messages)
            self.calls.append((schema.__name__, text))
            result = self.script.get(schema.__name__, DEFAULTS.get(schema.__name__))
            if isinstance(result, list):
                result = result.pop(0) if len(result) > 1 else result[0]
            value = result(text) if callable(result) else result
            if isinstance(value, Exception):
                raise value
            raw = AIMessage(value if isinstance(value, str) else json.dumps(value), usage_metadata=USAGE)
            try:
                return {"raw": raw, "parsed": schema.model_validate_json(str(raw.content)), "parsing_error": None}
            except ValueError as exc:
                return {"raw": raw, "parsed": None, "parsing_error": exc}

        return RunnableLambda(answer)

    def _generate(self, messages: list[BaseMessage], stop: Any = None, run_manager: Any = None, **_: Any) -> ChatResult:
        self.calls.append(("chat", "\n".join(str(m.content) for m in messages)))
        custom = self.script.get("chat")
        reply = custom(messages) if custom else self._chat(messages)
        reply.usage_metadata = USAGE
        return ChatResult(generations=[ChatGeneration(message=reply)])

    def _stream(self, messages: list[BaseMessage], stop: Any = None, run_manager: Any = None, **_: Any) -> Any:
        reply = self._generate(messages).generations[0].message
        words = re.findall(r"\S+\s*", str(reply.content)) or [""]
        for i, word in enumerate(words):
            calls = [{"name": c["name"], "args": json.dumps(c["args"]), "id": c["id"], "index": 0}
                     for c in reply.tool_calls] if i == 0 else []
            yield ChatGenerationChunk(message=AIMessageChunk(
                content=word, tool_call_chunks=calls, usage_metadata=USAGE if i == 0 else None))

    @staticmethod
    def _chat(messages: list[BaseMessage]) -> AIMessage:
        last = messages[-1]
        if last.type == "tool":
            return AIMessage(f"Done: {str(last.content)[:200]}")
        text = str(last.content).lower()
        tools: dict[str, tuple[str, dict[str, Any]]] = {
            "please analyse": ("start_analysis", {}), "please generate": ("generate_backlog", {}),
            "please publish": ("request_publication", {}), "status": ("project_status", {}),
            "remember": ("remember", {"scope": "user", "text": str(last.content)}),
        }
        for words, (name, args) in tools.items():
            if words in text:
                return AIMessage("", tool_calls=[{"name": name, "args": args, "id": "call1"}])
        return AIMessage("Hello from the fake model")
