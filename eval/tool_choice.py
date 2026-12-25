"""Does the orchestrator's model call the right tool? One call per case, about 2 minutes, models side by side.

sh scripts/live.sh -m eval.tool_choice openai/gpt-oss-20b qwen/qwen3.8-27b
"""
import asyncio
import json
import sys
from pathlib import Path

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_core.tools import tool

from app.agents.orchestrator import TOOLS
from app.llm import build_model, guarded
from app.prompts import prompt

CASES = [
    ("Split story 4: one story for the booking, one for the limits.", "change_stories"),
    ("Merge stories 2 and 3.", "change_stories"),
    ("Fusionne les stories 5 et 6.", "change_stories"),
    ("Rewrite S7 so that it mentions the phone.", "change_stories"),
    ("Remember that our team works in two-week sprints.", "remember"),
    ("Retiens que je préfère des titres courts.", "remember"),
    ("What does the specification say about late payments?", "task"),
    ("Does the client impose a hosting provider?", "task"),
    ("How many stories do we have now?", "project_status"),
    ("Please analyse the specification.", "start_analysis"),
    ("OK, write the backlog.", "generate_backlog"),
    ("Publish the approved items to GitHub.", "request_publication"),
    ("Thank you, that is all for today.", None),
]
HISTORY = [HumanMessage("Generate the backlog."),
           AIMessage("The backlog is ready (52 points): 5 epics, 14 stories. Review it in the Backlog tab.")]


@tool
def task(description: str, subagent_type: str) -> str:
    """Launch a sub-agent. spec-expert: answers one question about the content of the uploaded specification."""
    return ""


async def measure(name: str) -> dict[str, object]:
    model = build_model(name).bind_tools([*TOOLS, task])
    wrong = []
    for text, expected in CASES:
        messages = [SystemMessage(prompt("orchestrator")), *HISTORY, HumanMessage(text)]
        try:
            answer, _ = await guarded(name, 1700, lambda m=messages: model.ainvoke(m), lambda r: r)  # type: ignore[misc]
            called, said = [c["name"] for c in answer.tool_calls], str(answer.text)[:120]
        except Exception as exc:
            called, said = ["error"], str(exc)[:200]
        if called[:1] != ([expected] if expected else []):
            wrong.append({"message": text, "expected": expected, "called": called, "said": said})
    return {"right": len(CASES) - len(wrong), "cases": len(CASES), "wrong": wrong}


async def main() -> None:
    names = sys.argv[1:]
    results = dict(zip(names, await asyncio.gather(*map(measure, names)), strict=True))
    text = json.dumps(results, ensure_ascii=False, indent=1)
    (Path(__file__).parent / "results" / "tool-choice.json").write_text(text, "utf-8")
    print(text)


if __name__ == "__main__":
    asyncio.run(main())
