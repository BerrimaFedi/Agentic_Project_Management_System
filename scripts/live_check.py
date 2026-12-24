"""Real run against the started system: python scripts/live_check.py <specification> (uses model quota)."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from eval.client import Api  # noqa: E402

parser = argparse.ArgumentParser()
parser.add_argument("specification", type=Path)
parser.add_argument("--resume", nargs=4, metavar=("USER", "PASSWORD", "PROJECT", "THREAD"))
parser.add_argument("--url", default="http://app:8080")
parser.add_argument("--steps", default="chat,analyse,answer,generate")
args = parser.parse_args()

api = Api(args.url, *(args.resume or [])[:2])
if args.resume:
    api.project, api.thread = args.resume[2:]
    api.stream("/actions", {"action": "continue"})
else:
    api.new_project(args.specification.stem)
    api.upload(args.specification.name, args.specification.read_bytes())
print("user", api.username, api.password, "project", api.project, "thread", api.thread)
steps = args.steps.split(",")
if "chat" in steps:
    api.stream("/messages", {"text": "Hello! What is already in this project, and what can you do?"})
if "analyse" in steps:
    api.stream("/actions", {"action": "analyse"})
    print(json.dumps(api.get(f"/projects/{api.project}/analysis"), ensure_ascii=False, indent=1))
if "answer" in steps:
    api.stream("/messages", {"text": "Q1: use your best judgement and keep it simple\nskip"})
if "generate" in steps:
    api.stream("/actions", {"action": "generate"})
    print(json.dumps(api.get(f"/projects/{api.project}/backlog"), ensure_ascii=False, indent=1))
