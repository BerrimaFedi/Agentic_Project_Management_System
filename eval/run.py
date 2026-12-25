"""Run the system on the evaluation specifications and save its raw outputs. Uses model quota.

sh scripts/live.sh -m eval.run v1                     all specifications
sh scripts/live.sh -m eval.run v1 --only 02           one specification
When the daily quota is used up, the run waits and continues alone. "time (s)" then includes the waiting: compare
"model time (s)" instead. Finished specifications are skipped, so the command can be started again.
"""
import argparse
import json
import os
import time
from pathlib import Path
from typing import Any

import httpx
import psycopg
from psycopg.rows import dict_row

from eval.client import Api, Event

ROOT = Path(__file__).parent
QUOTA_PAUSE = 45 * 60  # the free tier gives back about one request every 14 minutes


def step(api: Api, path: str, body: Event) -> None:
    events = api.stream(path, body)
    errors = [e["text"] for e in events if e["type"] == "error"]
    while errors and "quota is used up" in errors[0]:
        # The thread is checkpointed: wait for the daily quota to refill, then continue where it stopped.
        print(f"Quota used up at {time.strftime('%H:%M')}, waiting {QUOTA_PAUSE // 60} minutes", flush=True)
        time.sleep(QUOTA_PAUSE)
        events = api.stream("/actions", {"action": "continue"})
        errors = [e["text"] for e in events if e["type"] == "error"]
    if errors:
        raise SystemExit(f"Stopped: {errors[0]}\nNothing was saved for this specification. Start again later.")


def run(url: str, spec: Path) -> dict[str, Any]:
    api = Api(url)
    api.new_project(spec.stem)
    upload = api.upload(spec.name, spec.read_bytes())
    api.http.patch(f"/api/projects/{api.project}", json={"language": upload["language"]}).raise_for_status()
    started = time.monotonic()
    step(api, "/actions", {"action": "analyse"})
    if api.get(f"/threads/{api.thread}")["pending"]:
        step(api, "/messages", {"text": "skip"})  # the same answer everywhere, so that versions are comparable
    step(api, "/actions", {"action": "generate"})
    seconds = round(time.monotonic() - started)
    with psycopg.connect(f"postgresql://apm:{os.environ['POSTGRES_PASSWORD']}@postgres:5432/apm", row_factory=dict_row) as conn:
        calls = conn.execute(
            "SELECT agent, model, output_schema, attempt, valid, error, input_tokens, output_tokens, latency_ms"
            " FROM llm_calls WHERE project_id = %s ORDER BY id", (api.project,)).fetchall()
    return {"specification": spec.name, "upload": upload, "seconds": seconds, "calls": calls,
            "analysis": api.get(f"/projects/{api.project}/analysis"), "backlog": api.get(f"/projects/{api.project}/backlog")}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("version", help="prompt version that the app is running, for example v1")
    parser.add_argument("--only", default="", help="start of the specification name")
    parser.add_argument("--url", default="http://app:8080")
    parser.add_argument("--save-as", default="", help="other results folder, for example to test another model")
    args = parser.parse_args()
    running = httpx.get(f"{args.url}/health").json()["prompt_version"]
    if running != args.version:
        raise SystemExit(f"The app runs prompts {running}. Set PROMPT_VERSION={args.version} in .env and restart it.")
    folder = ROOT / "results" / (args.save_as or args.version)
    folder.mkdir(parents=True, exist_ok=True)
    for spec in sorted((ROOT / "specs").iterdir()):
        target = folder / f"{spec.stem}.json"
        if spec.name.startswith(args.only) and not target.exists():
            print(f"== {spec.name}")
            target.write_text(json.dumps(run(args.url, spec), ensure_ascii=False, indent=1, default=str), "utf-8")


if __name__ == "__main__":
    main()
