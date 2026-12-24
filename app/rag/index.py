"""Index and search for specifications (per project) and the shared Scrum knowledge base."""
import asyncio
import hashlib
from dataclasses import dataclass
from pathlib import Path

from pgvector import Vector
from psycopg.types.json import Jsonb

from app import db
from app.config import get_settings
from app.ingestion.chunker import Chunk, chunk
from app.ingestion.parser import parse
from app.logs import log
from app.rag.embeddings import embed
from app.security import find_injections
from app.tracing import span


@dataclass
class Hit:
    id: int
    filename: str
    section: str
    content: str
    score: float


async def index_document(project_id: str | None, filename: str, data: bytes) -> dict[str, object]:
    """Parse, chunk, embed and store a file. The same filename replaces the previous version."""
    digest = hashlib.sha256(data).hexdigest()
    existing = await db.fetch_one(
        "SELECT id, sha256, warnings FROM documents WHERE project_id IS NOT DISTINCT FROM %s AND filename = %s",
        project_id, filename)
    if existing and existing["sha256"] == digest:
        return {"filename": filename, "status": "unchanged", "warnings": existing["warnings"]}
    chunks: list[Chunk] = chunk(await asyncio.to_thread(parse, filename, data))
    vectors = await embed([f"{c.section}\n{c.content}" for c in chunks])
    warnings = [] if project_id is None else [
        {"section": c.section, "text": text} for c in chunks for text in find_injections(c.content)]
    async with db.pool().connection() as conn, conn.transaction():
        if existing:
            await conn.execute("DELETE FROM documents WHERE id = %s", (existing["id"],))
        row = await (await conn.execute(
            "INSERT INTO documents (project_id, filename, sha256, warnings) VALUES (%s, %s, %s, %s) RETURNING id",
            (project_id, filename, digest, Jsonb(warnings)))).fetchone()
        assert row
        async with conn.cursor() as cur:
            await cur.executemany(
                "INSERT INTO chunks (document_id, project_id, position, section, content, embedding)"
                " VALUES (%s, %s, %s, %s, %s, %s)",
                [(row["id"], project_id, i, c.section, c.content, Vector(v))
                 for i, (c, v) in enumerate(zip(chunks, vectors, strict=True))])
    log("document_indexed", document_id=str(row["id"]), chunks=len(chunks), injection_warnings=len(warnings))
    return {"filename": filename, "status": "updated" if existing else "indexed", "chunks": len(chunks),
            "sections": list(dict.fromkeys(c.section for c in chunks)), "warnings": warnings}


async def load_knowledge_base() -> None:
    """Index the guideline files; unchanged files are skipped."""
    files = sorted(p for p in Path(get_settings().kb_dir).glob("*.md")  # noqa: ASYNC240
                   if p.name != "LICENSES.md")
    for path in files:
        await index_document(None, path.name, path.read_bytes())


async def project_chunks(project_id: str) -> list[Hit]:
    """The whole specification in reading order."""
    rows = await db.fetch(
        "SELECT c.id, d.filename, c.section, c.content FROM chunks c JOIN documents d ON d.id = c.document_id"
        " WHERE c.project_id = %s ORDER BY d.created_at, d.id, c.position", project_id)
    return [Hit(r["id"], r["filename"], r["section"], r["content"], 1.0) for r in rows]


async def search(query: str, project_id: str | None, limit: int = 4) -> list[Hit]:
    """Closest chunks of one project, or of the knowledge base when project_id is None."""
    scope = "specification" if project_id else "knowledge base"
    with span(f"retrieve {scope}", "retriever", query) as obs:
        vector = Vector((await embed([query]))[0])
        async with db.pool().connection() as conn, conn.transaction():
            # Without this the HNSW index may return only other projects' chunks, then filter them all out.
            await conn.execute("SET LOCAL hnsw.iterative_scan = strict_order")
            rows = await (await conn.execute(
                "SELECT c.id, d.filename, c.section, c.content, 1 - (c.embedding <=> %s) AS score"
                " FROM chunks c JOIN documents d ON d.id = c.document_id"
                " WHERE c.project_id IS NOT DISTINCT FROM %s ORDER BY c.embedding <=> %s LIMIT %s",
                (vector, project_id, vector, limit))).fetchall()
        hits = [Hit(**r) for r in rows]
        if obs:
            obs.update(output=[{"section": h.section, "score": round(h.score, 3)} for h in hits])
    log("retrieval", scope=scope, hits=len(hits))
    return hits
