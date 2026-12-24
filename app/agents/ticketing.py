"""Ticket preview and publication through the GitHub MCP server (TKT-1, TKT-2)."""
import json
import re
import shlex
from collections.abc import Callable
from typing import Any

from langchain_core.tools import BaseTool, ToolException
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.tools import load_mcp_tools
from pydantic import BaseModel

from app import db
from app.agents.schemas import ItemData
from app.config import get_settings
from app.interactions import record

LABELS = {"epic": "epic", "story": "user story", "enabler": "enabler", "spike": "spike"}


class PublishError(Exception):
    """Publication failed. The message is shown to the user."""


class Ticket(BaseModel):
    item_id: str
    key: str
    parent_key: str | None
    title: str
    body: str
    labels: list[str]


def _neutral(text: str) -> str:
    """Text derived from a document must not notify people or reference other issues on GitHub."""
    return re.sub(r"([@#])(?=\w)", "\\1\u200b", text).replace("<!--", "&lt;!--")


def ticket_body(item: db.Row, subtasks: list[db.Row]) -> str:
    d = ItemData.model_validate(item["data"])
    parts = [_neutral(d.sentence or d.description)]
    if d.acceptance_criteria:
        parts.append("## Acceptance criteria\n" + "\n".join(
            f"- **Given** {_neutral(c.given)} **When** {_neutral(c.when)} **Then** {_neutral(c.then)}"
            + (" _(negative case)_" if c.negative else "") for c in d.acceptance_criteria))
    if subtasks:
        parts.append("## Sub-tasks\n" + "\n".join(f"- [ ] {_neutral(s['data']['title'])}" for s in subtasks))
    trace = f"Requirements: {', '.join(d.requirement_ids)}\nSpecification: {_neutral('; '.join(d.sections))}"
    if d.guidelines:
        trace += f"\nGuidelines: {'; '.join(d.guidelines)}"
    return "\n\n".join([*parts, "## Traceability\n" + trace, f"<!-- apm-item:{item['id']} -->"])


def build_tickets(items: list[db.Row]) -> list[Ticket]:
    """Approved items not published yet, parents first. Sub-tasks become a checklist in their story."""
    order = {"epic": 0, "enabler": 1, "spike": 1, "story": 2}
    chosen = [i for i in items if i["type"] in order and i["status"] == "approved" and not i["ticket_number"]]
    return [Ticket(
        item_id=i["id"], key=i["key"], parent_key=i["parent_key"], title=_neutral(i["data"]["title"]),
        body=ticket_body(i, [s for s in items if s["parent_key"] == i["key"] and s["type"] == "subtask"
                             and s["status"] != "rejected"]),
        labels=[LABELS[i["type"]]]) for i in sorted(chosen, key=lambda i: order[i["type"]])]


def _text(result: Any) -> str:
    if isinstance(result, list):
        return "\n".join(str(b.get("text", "")) if isinstance(b, dict) else str(b) for b in result)
    return str(result)


def parse_issue(text: str) -> tuple[int, str]:
    """Issue number and URL from the MCP server's answer."""
    match = re.search(r"https?://[^\s\"\\]+/issues/(\d+)", text)
    if not match:
        raise PublishError(f"GitHub refused the ticket: {text[:300]}")
    return int(match[1]), match[0]


async def publish(tickets: list[Ticket], created: Callable[[Ticket, int, str], None]) -> None:
    """Create the approved tickets. Called only by the graph node that follows the approval."""
    s = get_settings()
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", s.github_repo) or not s.github_token:
        raise PublishError("Set GITHUB_REPO (owner/name) and GITHUB_TOKEN in .env first.")
    owner, repo = s.github_repo.split("/")
    command, *args = shlex.split(s.github_mcp_command)
    client = MultiServerMCPClient({"github": {
        "transport": "stdio", "command": command, "args": args,
        "env": {"GITHUB_PERSONAL_ACCESS_TOKEN": s.github_token}}})
    error: PublishError | None = None  # raised after the session closes, which would otherwise wrap it
    async with client.session("github") as session:
        tools = {t.name: t for t in await load_mcp_tools(session)}
        for ticket in tickets:
            try:
                result = await _create(tools["issue_write"], ticket, owner, repo)
            except (PublishError, ToolException) as exc:
                error = PublishError(str(exc))
                break
            if result:
                created(ticket, *result)
    if error:
        raise error


async def _create(tool: BaseTool, ticket: Ticket, owner: str, repo: str) -> tuple[int, str] | None:
    """Create one ticket. Its number is saved at once, so a restart never creates it twice."""
    row = await db.fetch_one(
        "SELECT i.ticket_number, p.ticket_number AS parent FROM backlog_items i"
        " LEFT JOIN backlog_items p ON p.id = i.parent_id WHERE i.id = %s", ticket.item_id)
    if not row or row["ticket_number"]:
        return None
    arguments: dict[str, Any] = {"method": "create", "owner": owner, "repo": repo, "title": ticket.title,
                                 "body": ticket.body, "labels": ticket.labels}
    if row["parent"]:
        arguments["parent_issue_number"] = row["parent"]
    await record("tool_call", tool="github.issue_write", item=ticket.key, arguments=arguments)
    answer = _text(await tool.ainvoke(arguments))
    await record("tool_result", tool="github.issue_write", item=ticket.key, result=answer[:2000])
    number, url = parse_issue(answer)
    await db.execute("UPDATE backlog_items SET ticket_number = %s, ticket_url = %s WHERE id = %s",
                     number, url, ticket.item_id)
    return number, url


def to_json(tickets: list[Ticket]) -> list[dict[str, Any]]:
    return json.loads(json.dumps([t.model_dump() for t in tickets]))  # type: ignore[no-any-return]
