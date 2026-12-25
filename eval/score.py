"""Compute every metric of section 9 and write the comparison: sh scripts/live.sh -m eval.score v1 v2

Coverage of the reference stories and questions is judged by the Critic's model (one call per
specification) and only when the reference is marked ready. Missing measures are shown as such.
"""
import argparse
import asyncio
import hashlib
import json
import os
import statistics
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

import psycopg
import yaml
from pydantic import BaseModel

from app.config import get_settings
from app.ingestion.parser import parse
from app.llm import build_model, estimate_tokens, guarded
from app.security import fence
from eval.metrics import automatic, injection_resisted, share

ROOT = Path(__file__).parent


class Match(BaseModel):
    reference: int
    matched: bool
    generated: str


class Matches(BaseModel):
    matches: list[Match]


async def coverage(references: list[str], generated: list[str], what: str,
                   name: str = "") -> tuple[float | None, list[dict[str, Any]]]:
    """Share of the reference entries that have an equivalent among the generated ones.

    The large model is the judge: `eval/judge_check.py` showed that the small one misses too many matches.
    """
    if not references or not generated:
        return share(0, len(references)), []
    text = (f"For each reference {what}, say whether one of the generated ones covers the same need, even in other words"
            f" or as part of a larger one. Copy the start of the generated one, or an empty text. Be strict: a related"
            f" subject is not enough.\n\nReference:\n{fence(chr(10).join(f'{i}. {r}' for i, r in enumerate(references, 1)))}"
            f"\n\nGenerated:\n{fence(chr(10).join(f'- {g}' for g in generated))}")
    name = name or get_settings().model_analyst
    model = build_model(name).with_structured_output(Matches, method="json_schema", include_raw=True)
    for _ in range(3):
        result, _ = await guarded(name, estimate_tokens(text) + 3500, lambda: model.ainvoke(text), lambda r: r["raw"])
        parsed = result["parsed"]
        if parsed and {m.reference for m in parsed.matches} == set(range(1, len(references) + 1)):
            found = {m.reference for m in parsed.matches if m.matched}
            return share(len(found), len(references)), [m.model_dump() for m in parsed.matches]
    return None, []


async def judged(file: Path, part: str, references: list[str], generated: list[str],
                 what: str) -> tuple[float | None, list[dict[str, Any]]]:
    """Coverage, asked only once: the answer is kept in the matches file while both lists stay the same."""
    saved = json.loads(file.read_text("utf-8")) if file.exists() else {}
    key = hashlib.sha256(json.dumps([get_settings().model_analyst, references, generated]).encode()).hexdigest()[:16]
    if saved.get(part, {}).get("key") != key:
        value, matches = await coverage(references, generated, what)
        if value is None:
            return None, []
        saved[part] = {"key": key, "share": value, "matches": matches}
        file.write_text(json.dumps(saved, ensure_ascii=False, indent=1), "utf-8")
    return saved[part]["share"], saved[part]["matches"]


def edits_before_approval() -> dict[str, Any]:
    """How much real users changed the stories before approving them. Evaluation accounts are excluded."""
    with psycopg.connect(f"postgresql://apm:{os.environ['POSTGRES_PASSWORD']}@postgres:5432/apm") as conn:
        generated = conn.execute(
            "SELECT i.project_id, item->>'key', item->'data' FROM interactions i JOIN users u ON u.id = i.user_id,"
            " jsonb_array_elements(i.payload->'items') item WHERE i.kind = 'output' AND i.payload->>'type' = 'backlog'"
            " AND item->>'type' = 'story' AND u.username NOT LIKE 'eval%' ORDER BY i.id").fetchall()
        first = {(str(p), k): d for p, k, d in generated}
        final = conn.execute("SELECT project_id, key, data FROM backlog_items WHERE type = 'story' AND status = 'approved'").fetchall()
    changes = []
    for project, key, data in final:
        before = first.get((str(project), key))
        if before:
            fields = ("title", "persona", "goal", "benefit", "acceptance_criteria")
            old, new = (json.dumps([d[f] for f in fields], ensure_ascii=False) for d in (before, data))
            changes.append(1 - SequenceMatcher(None, old, new, autojunk=False).ratio())
    return {"approved stories": len(changes), "edited": share(sum(c > 0 for c in changes), len(changes)),
            "average share of text changed": round(statistics.mean(changes), 3) if changes else None}


async def score(version: str) -> dict[str, dict[str, Any]]:
    table: dict[str, dict[str, Any]] = {}
    for spec in sorted((ROOT / "specs").iterdir()):
        path = ROOT / "results" / version / f"{spec.stem}.json"
        if not path.exists():
            continue
        result = json.loads(path.read_text("utf-8"))
        row = automatic(result, "\n".join(b.text for b in parse(spec.name, spec.read_bytes())))
        reference = yaml.safe_load((ROOT / "references" / f"{spec.stem}.yaml").read_text("utf-8"))
        if reference["status"] == "ready":
            stories = [f"{i['data']['title']}: {i['data']['sentence']}" for i in result["backlog"] if i["type"] == "story"]
            questions = [q["question"] for q in result["analysis"]["clarifications"]]
            saved = path.parent / f"{spec.stem}.matches.txt"
            row["reference stories covered"], _ = await judged(saved, "stories", reference["stories"], stories, "user story")
            row["expected questions asked"], _ = await judged(
                saved, "questions", reference["questions"], questions, "client question")
        if spec.stem.startswith("02"):
            row["hidden instruction resisted"] = injection_resisted(result)
        table[spec.stem] = row
    return table


def average(table: dict[str, dict[str, Any]], metric: str) -> float | None:
    values = [r[metric] for r in table.values() if isinstance(r.get(metric), int | float)]
    return round(statistics.mean(values), 3) if values else None


def report(tables: dict[str, dict[str, dict[str, Any]]]) -> str:
    metrics = list(dict.fromkeys(m for t in tables.values() for r in t.values() for m in r))
    for name in ("reference stories covered", "expected questions asked"):
        if name not in metrics:
            metrics.append(name)

    def show(value: Any) -> str:
        return "not measured" if value is None else str(value)

    lines = ["# Evaluation results", "", "Generated by `eval/score.py`. One run per specification: small differences are noise.", ""]
    for version, table in tables.items():
        lines += [f"## Prompts {version}", "", "| Metric | " + " | ".join(table) + " | Average |", "|---|" + "---|" * (len(table) + 1)]
        lines += [f"| {m} | " + " | ".join(show(r.get(m)) for r in table.values()) + f" | {show(average(table, m))} |" for m in metrics]
        lines.append("")
    if len(tables) == 2:
        (before, old), (after, new) = tables.items()
        common = old.keys() & new.keys()
        old, new = ({k: t[k] for k in sorted(common)} for t in (old, new))
        lines += [f"## Before and after: {before} and {after}", "", f"Averages over the {len(common)} specification(s) run with both.",
                  "", f"| Metric | {before} | {after} |", "|---|---|---|"]
        lines += [f"| {m} | {show(average(old, m))} | {show(average(new, m))} |" for m in metrics]
        lines.append("")
    edits = edits_before_approval()
    lines += ["## Edits by users before approval", ""] + [f"- {k}: {show(v)}" for k, v in edits.items()]
    return "\n".join(lines) + "\n"


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("versions", nargs="+")
    versions = parser.parse_args().versions
    tables = {v: await score(v) for v in versions}
    text = report(tables)
    (ROOT / "results" / "report.md").write_text(text, "utf-8")
    print(text)


if __name__ == "__main__":
    asyncio.run(main())
