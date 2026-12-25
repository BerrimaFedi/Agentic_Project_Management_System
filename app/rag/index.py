"""Index and search for specifications (per project) and the shared Scrum knowledge base."""
import asyncio
import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from langdetect import DetectorFactory, LangDetectException, detect
from pgvector import Vector
from psycopg.types.json import Jsonb

from app import db
from app.config import get_settings
from app.ingestion.chunker import Chunk, chunk
from app.ingestion.parser import parse
from app.logs import log
from app.rag.embeddings import embed, rerank
from app.security import find_injections
from app.tracing import span

Kind = Literal["spec", "guideline"]
Scope = Literal["specification", "knowledge base"]
CANDIDATES = 12
_CHUNKS = "SELECT c.id, d.filename, c.section, c.content FROM chunks c JOIN documents d ON d.id = c.document_id WHERE "
_SELECT: dict[Scope, str] = {
    "specification": _CHUNKS + "d.kind = 'spec' AND c.project_id = %s ",
    "knowledge base": _CHUNKS + "d.kind = 'guideline' AND (c.project_id IS NULL OR c.project_id = %s) ",
}


@dataclass(frozen=True)
class Mode:
    vectors: bool
    keywords: bool
    rerank: bool
    blend: bool = False


MODES = {
    "vectors": Mode(True, False, False), "keywords": Mode(False, True, False),
    "hybrid": Mode(True, True, False), "hybrid+rerank": Mode(True, True, True),
    "hybrid+blend": Mode(True, True, True, blend=True),
}


@dataclass
class Hit:
    id: int
    filename: str
    section: str
    content: str
    score: float


async def index_document(project_id: str | None, filename: str, data: bytes, kind: Kind = "spec") -> dict[str, object]:
    """Parse, chunk, embed and store a file. The same filename replaces the previous version (RAG-4)."""
    digest = hashlib.sha256(data).hexdigest()
    existing = await db.fetch_one(
        "SELECT id, sha256, kind, warnings FROM documents WHERE project_id IS NOT DISTINCT FROM %s AND filename = %s",
        project_id, filename)
    if existing and (existing["sha256"], existing["kind"]) == (digest, kind):
        return {"filename": filename, "status": "unchanged", "warnings": existing["warnings"]}
    chunks: list[Chunk] = chunk(await asyncio.to_thread(parse, filename, data))
    vectors = await embed([f"{c.section}\n{c.content}" for c in chunks])
    warnings = [] if project_id is None else [
        {"section": c.section, "text": text} for c in chunks for text in find_injections(c.content)]
    language = detect_language(" ".join(c.content for c in chunks))
    async with db.pool().connection() as conn, conn.transaction():
        if existing:
            await conn.execute("DELETE FROM documents WHERE id = %s", (existing["id"],))
        row = await (await conn.execute(
            "INSERT INTO documents (project_id, filename, sha256, warnings, kind, language)"
            " VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
            (project_id, filename, digest, Jsonb(warnings), kind, language))).fetchone()
        assert row
        async with conn.cursor() as cur:
            await cur.executemany(
                "INSERT INTO chunks (document_id, project_id, position, section, content, embedding)"
                " VALUES (%s, %s, %s, %s, %s, %s)",
                [(row["id"], project_id, i, c.section, c.content, Vector(v))
                 for i, (c, v) in enumerate(zip(chunks, vectors, strict=True))])
    log("document_indexed", document_id=str(row["id"]), chunks=len(chunks), injection_warnings=len(warnings))
    return {"filename": filename, "status": "updated" if existing else "indexed", "chunks": len(chunks),
            "language": language, "sections": list(dict.fromkeys(c.section for c in chunks)), "warnings": warnings}


def detect_language(text: str) -> str:
    """'fr' or 'en' (ING-3)."""
    DetectorFactory.seed = 0
    try:
        return "fr" if detect(text[:5000]) == "fr" else "en"
    except LangDetectException:
        return "en"


async def load_knowledge_base() -> list[dict[str, object]]:
    """Index the shared guideline files. Unchanged files are skipped, deleted files are removed."""
    files = sorted(p for p in Path(get_settings().kb_dir).glob("*.md")  # noqa: ASYNC240
                   if p.name != "LICENSES.md")
    results = [await index_document(None, path.name, path.read_bytes(), "guideline") for path in files]
    await db.execute("DELETE FROM documents WHERE project_id IS NULL AND NOT filename = ANY(%s)", [p.name for p in files])
    return [{"filename": r["filename"], "status": r["status"]} for r in results]


async def project_chunks(project_id: str) -> list[Hit]:
    """The whole specification in reading order."""
    rows = await db.fetch(
        "SELECT c.id, d.filename, c.section, c.content FROM chunks c JOIN documents d ON d.id = c.document_id"
        " WHERE c.project_id = %s AND d.kind = 'spec' ORDER BY d.created_at, d.id, c.position", project_id)
    return [Hit(r["id"], r["filename"], r["section"], r["content"], 1.0) for r in rows]


async def search_specification(query: str, project_id: str, limit: int = 5) -> list[Hit]:
    return await _search(query, "specification", project_id, limit)


async def search_guidelines(query: str, project_id: str | None, limit: int = 2) -> list[Hit]:
    """Shared guidelines, plus those this project added for itself."""
    return await _search(query, "knowledge base", project_id, limit)


async def _search(query: str, scope: Scope, project_id: str | None, limit: int) -> list[Hit]:
    with span(f"retrieve {scope}", "retriever", query) as obs:
        hits = await rank(query, scope, project_id, limit, MODES["hybrid+rerank"])
        if obs:
            obs.update(output=[{"section": h.section, "score": round(h.score, 3)} for h in hits])
    log("retrieval", scope=scope, hits=len(hits))
    return hits


async def rank(query: str, scope: Scope, project_id: str | None, limit: int, mode: Mode) -> list[Hit]:
    """Hybrid search (RAG-3): vector and keyword rankings merged, then re-ranked by a cross-encoder."""
    rankings: list[list[db.Row]] = []
    select = _SELECT[scope]
    async with db.pool().connection() as conn, conn.transaction():
        if mode.vectors:
            vector = Vector((await embed([query]))[0])
            # Without this the HNSW index may return only other projects' chunks, then filter them all out.
            await conn.execute("SET LOCAL hnsw.iterative_scan = strict_order")
            rankings.append(await (await conn.execute(
                select + "ORDER BY c.embedding <=> %s LIMIT %s", (project_id, vector, CANDIDATES))).fetchall())
        words = " | ".join(dict.fromkeys(w for w in re.findall(r"\w+", query.lower()) if len(w) > 2))
        if mode.keywords and words:
            rankings.append(await (await conn.execute(
                select + "AND c.words @@ to_tsquery('simple', %s)"
                " ORDER BY ts_rank_cd(c.words, to_tsquery('simple', %s), 1) DESC, c.id LIMIT %s",
                (project_id, words, words, CANDIDATES))).fetchall())
    # Reciprocal rank fusion: a chunk scores by its place in each ranking, so no scale has to be tuned.
    scores: dict[int, float] = {}
    rows = {r["id"]: r for ranking in rankings for r in ranking}
    for ranking in rankings:
        for place, row in enumerate(ranking):
            scores[row["id"]] = scores.get(row["id"], 0) + 1 / (60 + place)
    hits = [Hit(**rows[i], score=scores[i]) for i in sorted(scores, key=lambda i: -scores[i])[:CANDIDATES]]
    if mode.rerank and len(hits) > 1:
        relevance = await rerank(query, [f"{h.section}\n{h.content}" for h in hits])
        if relevance:
            best_first = sorted(zip(hits, relevance, strict=True), key=lambda pair: -pair[1])
            for place, (hit, _) in enumerate(best_first):
                # "blend" counts the re-ranker as one more vote; otherwise its order replaces the others.
                hit.score = 1 / (60 + place) + (hit.score if mode.blend else 0)
            hits.sort(key=lambda h: -h.score)
    return hits[:limit]
