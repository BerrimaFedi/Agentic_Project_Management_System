"""Measure retrieval quality for each search mode (RAG-3). Uses no language model.

sh scripts/live.sh -m eval.retrieval
"""
import asyncio
import json
import os
import statistics
import time
import uuid
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).parent


async def main() -> None:
    import psycopg

    server = f"postgresql://apm:{os.environ['POSTGRES_PASSWORD']}@postgres:5432"
    name = f"retrieval_{uuid.uuid4().hex[:8]}"
    os.environ.update(DATABASE_URL=f"{server}/{name}", LANGFUSE_ENABLED="false")
    from app import db
    from app.config import get_settings
    from app.rag.index import MODES, index_document, load_knowledge_base, rank

    with psycopg.connect(f"{server}/apm", autocommit=True) as conn:
        conn.execute(f'CREATE DATABASE "{name}"')  # type: ignore[arg-type]
    cases = json.loads((ROOT / "retrieval.json").read_text("utf-8"))
    try:
        pool = await db.open_pool(os.environ["DATABASE_URL"])
        await load_knowledge_base()
        user = await db.fetch_one("INSERT INTO users (username, password_hash) VALUES ('eval', '-') RETURNING id")
        assert user
        projects: dict[str, str] = {}
        for spec in {c["spec"] for c in cases if c["spec"]}:
            row = await db.fetch_one("INSERT INTO projects (owner_id, name) VALUES (%s, %s) RETURNING id::text", user["id"], spec)
            assert row
            projects[spec] = row["id"]
            await index_document(row["id"], spec, (ROOT / "specs" / spec).read_bytes())
        await rank("warm up", "knowledge base", None, 1, MODES["hybrid+rerank"])
        results = {}
        for label, mode in MODES.items():
            places: list[int] = []
            durations: list[float] = []
            missed: dict[str, list[str]] = defaultdict(list)
            for case in cases:
                started = time.perf_counter()
                hits = await rank(case["query"], "specification" if case["spec"] else "knowledge base",
                                  projects.get(case["spec"]), 5, mode)
                durations.append((time.perf_counter() - started) * 1000)
                names = [h.section.split(" > ")[-1] for h in hits]
                places.append(next((i for i, n in enumerate(names, 1) if n in case["sections"]), 0))
                if places[-1] != 1:
                    missed["not first"].append(case["query"])
            results[label] = {
                "queries": len(cases), "hit@1": round(sum(p == 1 for p in places) / len(places), 3),
                "hit@3": round(sum(0 < p <= 3 for p in places) / len(places), 3),
                "mrr@5": round(statistics.mean(1 / p if p else 0 for p in places), 3),
                "median_ms": round(statistics.median(durations)), "not_first": missed["not first"]}
        await pool.close()
    finally:
        with psycopg.connect(f"{server}/apm", autocommit=True) as conn:
            conn.execute(f'DROP DATABASE "{name}" WITH (FORCE)')  # type: ignore[arg-type]
    print(json.dumps({"embedding": get_settings().embedding_model, "reranker": get_settings().rerank_model,
                      "modes": results}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    asyncio.run(main())
