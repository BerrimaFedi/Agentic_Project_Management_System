"""Can the judge of `eval.score` be trusted? Compares its matches with matches made by reading, for the client questions.

    sh scripts/live.sh -m eval.judge_check openai/gpt-oss-20b openai/gpt-oss-120b
"""
import asyncio
import json
import sys

import yaml

from eval import score

# Expected questions really asked, found by reading the lists before running this check. "Unsure" ones count neither way.
READ: dict[tuple[str, str], tuple[set[int], set[int]]] = {
    ("v1", "01-tool-library"): ({2, 3, 6}, set()), ("v2", "01-tool-library"): ({1, 2, 3, 6}, set()),
    ("v1", "02-event-tickets"): ({1}, {2}), ("v2", "02-event-tickets"): ({1}, set()),
    ("v1", "03-cantine"): ({1, 5}, set()), ("v2", "03-cantine"): ({1}, {2}),
    ("v1", "04-field-service"): ({1}, set()), ("v2", "04-field-service"): ({1}, set()),
    ("v1", "05-volunteering"): ({1, 7, 8}, {6}), ("v2", "05-volunteering"): ({1, 7, 8}, {6}),
}


async def check(model: str) -> dict[str, object]:
    missed, invented, failed, total = [], [], [], 0
    for (version, spec), (yes, unsure) in READ.items():
        reference = yaml.safe_load((score.ROOT / "references" / f"{spec}.yaml").read_text("utf-8"))["questions"]
        result = json.loads((score.ROOT / "results" / version / f"{spec}.json").read_text("utf-8"))
        asked = [q["question"] for q in result["analysis"]["clarifications"]]
        value, matches = await score.coverage(reference, asked, "client question", model)
        if value is None:
            failed.append(f"{version} {spec}")
            continue
        found = {m["reference"] for m in matches if m["matched"]}
        total += len(yes)
        missed += [f"{version} {spec} Q{n}" for n in sorted(yes - found)]
        invented += [f"{version} {spec} Q{n}" for n in sorted(found - yes - unsure)]
    return {"model": model, "clear matches": total, "missed": missed, "invented": invented, "no valid answer": failed}


async def main() -> None:
    for row in await asyncio.gather(*(check(m) for m in sys.argv[1:])):
        print(json.dumps(row, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    asyncio.run(main())
