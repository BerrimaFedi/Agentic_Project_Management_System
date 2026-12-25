"""Real check of the chat features on a project that already has a backlog (uses about 8 model calls).

sh scripts/live.sh scripts/live_edit.py USER PASSWORD PROJECT THREAD
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from eval.client import Api  # noqa: E402

api = Api("http://app:8080", *sys.argv[1:3])
api.project, api.thread = sys.argv[3:5]


def say(text: str) -> str:
    print(f"\n> {text}")
    replies = [e["text"] for e in api.stream("/messages", {"text": text}) if e["type"] in ("message", "error")]
    print("\n".join(replies))
    return "\n".join(replies)


def stories() -> dict[str, str]:
    items = api.get(f"/projects/{api.project}/backlog")
    return {i["key"]: f"{i['data']['title']} ({i['data'].get('points')} points)" for i in items if i["type"] == "story"}


before = stories()
say("What does the specification say about late returns? Cite the section.")
say("Does the specification say which payment provider to use?")
say("Remember that our team works in two-week sprints.")
print("memories:", api.get(f"/projects/{api.project}/memories"))
say("Split story 4: one story for the reservation, one for the limits.")
after = stories()
print("changed:", {k: v for k, v in after.items() if before.get(k) != v}, "removed:", before.keys() - after.keys())
say("Merge stories 2 and 3.")
last = stories()
print("changed:", {k: v for k, v in last.items() if after.get(k) != v}, "removed:", after.keys() - last.keys())
