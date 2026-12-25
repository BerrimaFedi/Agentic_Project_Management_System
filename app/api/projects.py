"""Projects, documents, requirements, backlog items and feedback."""
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Form, HTTPException, Response, UploadFile
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from app import db, export, projects, tracing
from app.agents.quality import client_words, ready_problems
from app.agents.schemas import Item, ItemData
from app.agents.ticketing import Mapping, get_mapping
from app.api.access import own_item, own_project
from app.auth import CurrentUser
from app.config import get_settings
from app.ingestion.parser import ParseError
from app.interactions import record
from app.rag.index import index_document, load_knowledge_base

router = APIRouter(prefix="/api")


class NewProject(BaseModel):
    name: str = Field(min_length=1, max_length=100)


class ProjectChange(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    language: Literal["en", "fr"] | None = None


class ItemChange(BaseModel):
    status: Literal["draft", "approved", "rejected"] | None = None
    data: ItemData | None = None


@router.get("/projects/{project_id}/mapping")
async def read_mapping(user: CurrentUser, project_id: UUID) -> Mapping:
    await own_project(user, project_id)
    return await get_mapping(str(project_id))


@router.put("/projects/{project_id}/mapping")
async def save_mapping(user: CurrentUser, project_id: UUID, body: Mapping) -> Mapping:
    await own_project(user, project_id)
    await db.execute("UPDATE projects SET mapping = %s WHERE id = %s", Jsonb(body.model_dump()), project_id)
    return body


class Feedback(BaseModel):
    target: Literal["message", "item", "analysis"]
    target_id: str = Field(max_length=60)
    value: Literal["up", "down"]
    comment: str = Field(default="", max_length=2000)


@router.get("/projects")
async def list_projects(user: CurrentUser) -> list[db.Row]:
    return await db.fetch("SELECT id::text, name, language FROM projects WHERE owner_id = %s"
                          " ORDER BY created_at DESC", user.id)


@router.post("/projects", status_code=201)
async def create_project(user: CurrentUser, body: NewProject) -> db.Row:
    row = await db.fetch_one("INSERT INTO projects (owner_id, name) VALUES (%s, %s) RETURNING id::text, name, language",
                             user.id, body.name)
    assert row
    return row


@router.patch("/projects/{project_id}", status_code=204)
async def change_project(user: CurrentUser, project_id: UUID, body: ProjectChange) -> None:
    """Rename the project or choose the language of its analysis and backlog (ING-3)."""
    await own_project(user, project_id)
    await db.execute("UPDATE projects SET name = coalesce(%s, name), language = coalesce(%s, language) WHERE id = %s",
                     body.name, body.language, project_id)


@router.get("/projects/{project_id}/documents")
async def list_documents(user: CurrentUser, project_id: UUID) -> list[db.Row]:
    await own_project(user, project_id)
    return await db.fetch(
        "SELECT d.id::text, d.filename, d.kind, d.language, d.warnings, count(c.id) AS chunks"
        " FROM documents d LEFT JOIN chunks c ON c.document_id = d.id"
        " WHERE d.project_id = %s GROUP BY d.id ORDER BY d.created_at", project_id)


@router.post("/projects/{project_id}/documents", status_code=201)
async def upload_document(user: CurrentUser, project_id: UUID, file: UploadFile,
                          kind: Annotated[Literal["spec", "guideline"], Form()] = "spec") -> dict[str, object]:
    await own_project(user, project_id)
    limit = get_settings().max_upload_mb * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"The file is larger than {get_settings().max_upload_mb} MB.")
    filename = (file.filename or "specification").replace("\\", "/").split("/")[-1][:200]
    try:
        result = await index_document(str(project_id), filename, data, kind)
    except ParseError as exc:
        raise HTTPException(422, str(exc)) from exc
    await record("upload", **result)
    return result


@router.delete("/projects/{project_id}/documents/{document_id}", status_code=204)
async def delete_document(user: CurrentUser, project_id: UUID, document_id: UUID) -> None:
    await own_project(user, project_id)
    if not await db.execute("DELETE FROM documents WHERE id = %s AND project_id = %s", document_id, project_id):
        raise HTTPException(404, "Document not found.")
    await record("human_edit", action="delete_document", document_id=str(document_id))


@router.post("/knowledge/reindex")
async def reindex_knowledge(user: CurrentUser) -> list[dict[str, object]]:
    """Read the shared guideline files of kb/ again, without restarting (RAG-4)."""
    return await load_knowledge_base()


@router.get("/projects/{project_id}/analysis")
async def get_analysis(user: CurrentUser, project_id: UUID) -> dict[str, object]:
    await own_project(user, project_id)
    analysis = await projects.latest_analysis(str(project_id))
    return {"analysis": analysis, "clarifications": await projects.clarifications(str(project_id))}


@router.get("/projects/{project_id}/backlog")
async def get_backlog(user: CurrentUser, project_id: UUID) -> list[db.Row]:
    await own_project(user, project_id)
    return await projects.backlog(str(project_id))


@router.get("/projects/{project_id}/backlog/export")
async def export_backlog(user: CurrentUser, project_id: UUID, format: Literal["json", "csv", "md"]) -> Response:
    """The whole backlog as a file. Rejected items are included, with their status."""
    await own_project(user, project_id)
    write, media_type = export.FORMATS[format]
    return Response(write(await projects.backlog(str(project_id))), media_type=media_type,
                    headers={"Content-Disposition": f'attachment; filename="backlog.{format}"'})


@router.post("/projects/{project_id}/backlog/approve", status_code=204)
async def approve_drafts(user: CurrentUser, project_id: UUID) -> None:
    """Approve every item that is still a draft. Nothing is sent to GitHub."""
    await own_project(user, project_id)
    changed = await db.fetch("UPDATE backlog_items SET status = 'approved' WHERE project_id = %s AND status = 'draft'"
                             " RETURNING key", project_id)
    await record("human_edit", action="approve_all", items=[c["key"] for c in changed])


@router.patch("/items/{item_id}", status_code=204)
async def change_item(user: CurrentUser, item_id: UUID, body: ItemChange) -> None:
    item = await own_item(user, item_id)
    if body.data:
        if item["type"] == "story" and (len(body.data.acceptance_criteria) < 2 or not body.data.sentence):
            raise HTTPException(422, "A story needs a persona and at least two acceptance criteria.")
        # Traceability comes from the analysis and cannot be edited by hand.
        kept = {k: item["data"][k] for k in ("requirement_ids", "sections", "guidelines")}
        data = {**body.data.model_dump(), **kept}
        if item["type"] == "story":
            edited = Item(key=item["key"], type="story", data=ItemData.model_validate(data))
            # The Critic judged the old text, so only the checks made by code remain after an edit.
            data["quality"] = {"invest": {}, "problems": ready_problems(edited, await client_words(item["project_id"]))}
        await db.execute("UPDATE backlog_items SET data = %s, updated_at = now() WHERE id = %s", Jsonb(data), item_id)
        await record("human_edit", action="edit", item=item["key"], before=item["data"], after=data)
    if body.status:
        # A decision on an epic or a story also applies to what it contains.
        await db.execute(
            "WITH RECURSIVE tree AS (SELECT id FROM backlog_items WHERE id = %s UNION ALL"
            " SELECT b.id FROM backlog_items b JOIN tree t ON b.parent_id = t.id)"
            " UPDATE backlog_items SET status = %s, updated_at = now() WHERE id IN (SELECT id FROM tree)",
            item_id, body.status)
        await record("human_edit", action=body.status, item=item["key"], before=item["status"])


@router.post("/projects/{project_id}/feedback", status_code=201)
async def give_feedback(user: CurrentUser, project_id: UUID, body: Feedback) -> dict[str, int]:
    """Thumbs up or down with a comment on a message, a backlog item or the analysis (LOG-2)."""
    await own_project(user, project_id)
    if body.target == "message":
        source = await db.fetch_one(
            "SELECT trace_id FROM interactions WHERE id = %s AND project_id = %s AND kind = 'agent_message'",
            int(body.target_id.removeprefix("i") or 0) if body.target_id.removeprefix("i").isdigit() else 0, project_id)
    elif body.target == "item":
        source = await db.fetch_one(
            "SELECT (SELECT trace_id FROM interactions WHERE project_id = %s AND kind = 'output'"
            " AND payload->>'type' = 'backlog' ORDER BY id DESC LIMIT 1) AS trace_id FROM backlog_items"
            " WHERE project_id = %s AND key = %s", project_id, project_id, body.target_id)
    else:
        source = await db.fetch_one("SELECT trace_id FROM interactions WHERE project_id = %s AND kind = 'output'"
                                    " AND payload->>'type' = 'analysis' ORDER BY id DESC LIMIT 1", project_id)
    if not source:
        raise HTTPException(404, "Nothing to rate.")
    interaction = await record("feedback", **body.model_dump(), rated_trace_id=source["trace_id"])
    if source["trace_id"]:
        tracing.score(source["trace_id"], "user_feedback", 1 if body.value == "up" else 0, body.comment or None)
    return {"id": interaction}
