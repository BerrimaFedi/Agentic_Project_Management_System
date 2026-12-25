"""Ticket preview and publication through the GitHub MCP server (TKT-1 to TKT-4)."""
import hashlib
import json
import re
import shlex
from collections.abc import Callable
from typing import Any, Literal

from langchain_core.tools import BaseTool, ToolException
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.tools import load_mcp_tools
from pydantic import BaseModel, Field

from app import db
from app.agents.schemas import ItemData, ItemType, Priority
from app.config import get_settings
from app.context import get_context
from app.interactions import record

HEADINGS = {
    "en": {"criteria": "Acceptance criteria", "given": "Given", "when": "When", "then": "Then", "negative": "negative case",
           "subtasks": "Sub-tasks", "estimate": "Estimate and priority", "trace": "Traceability"},
    "fr": {"criteria": "Critères d'acceptation", "given": "Étant donné", "when": "Quand", "then": "Alors",
           "negative": "cas négatif", "subtasks": "Sous-tâches", "estimate": "Estimation et priorité",
           "trace": "Traçabilité"},
}


class PublishError(Exception):
    """Publication failed. The message is shown to the user."""


class Mapping(BaseModel):
    """How backlog fields become GitHub fields. Each project can change it (TKT-4)."""

    type_labels: dict[ItemType, str] = {"epic": "epic", "story": "user story", "subtask": "sub-task",
                                        "enabler": "enabler", "spike": "spike"}
    priority_labels: dict[Priority, str] = {"must": "priority: must", "should": "priority: should",
                                            "could": "priority: could", "wont": "priority: won't"}
    points_label: str = Field(default="points: {points}", max_length=40)
    issue_types: dict[ItemType, str] = {}  # GitHub issue types exist only in organisations
    extra_labels: list[str] = Field(default=[], max_length=10)
    link_parents: bool = True
    subtasks: Literal["checklist", "issues"] = "checklist"

    def labels(self, item_type: ItemType, data: ItemData) -> list[str]:
        found = [self.type_labels.get(item_type, ""), self.priority_labels.get(data.priority, "") if data.priority else "",
                 self.points_label.replace("{points}", str(data.points)) if data.points else "", *self.extra_labels]
        return [label[:50] for label in dict.fromkeys(found) if label]

    def manages(self, label: str) -> bool:
        """True for labels written by this mapping; the others were added by people and are kept."""
        pattern = re.escape(self.points_label).replace(re.escape("{points}"), r"\d+")
        return (label in {*self.type_labels.values(), *self.priority_labels.values(), *self.extra_labels}
                or bool(re.fullmatch(pattern, label)))


class Ticket(BaseModel):
    action: Literal["create", "update", "close"]
    item_id: str | None = None
    key: str = ""
    parent_key: str | None = None
    number: int | None = None
    title: str
    body: str = ""
    labels: list[str] = []
    issue_type: str | None = None

    @property
    def digest(self) -> str:
        """Changes when anything visible in the ticket changes."""
        content = [self.title, self.body, sorted(self.labels), self.issue_type]
        return hashlib.sha256(json.dumps(content).encode()).hexdigest()


def reference(item_id: str) -> str:
    """Visible mark in the ticket, used to recognise a ticket that was already created."""
    return f"apm-{item_id}"


def _neutral(text: str) -> str:
    """Text derived from a document must not notify people or reference other issues on GitHub."""
    return re.sub(r"([@#])(?=\w)", "\\1\u200b", text).replace("<!--", "&lt;!--")


def ticket_body(item: db.Row, subtasks: list[db.Row]) -> str:
    d = ItemData.model_validate(item["data"])
    t = HEADINGS[d.language]
    parts = [_neutral(d.sentence or d.description)]
    if d.acceptance_criteria:
        parts.append(f"## {t['criteria']}\n" + "\n".join(
            f"- **{t['given']}** {_neutral(c.given)} **{t['when']}** {_neutral(c.when)} **{t['then']}** {_neutral(c.then)}"
            + (f" _({t['negative']})_" if c.negative else "") for c in d.acceptance_criteria))
    if subtasks:
        parts.append(f"## {t['subtasks']}\n" + "\n".join(f"- [ ] {_neutral(s['data']['title'])}" for s in subtasks))
    if d.points and d.priority:
        parts.append(f"## {t['estimate']}\n- {d.points} points: {_neutral(d.points_reason)}\n"
                     f"- {d.priority}: {_neutral(d.priority_reason)}")
    trace = f"Requirements: {', '.join(d.requirement_ids)}\nSpecification: {_neutral('; '.join(d.sections))}"
    if d.guidelines:
        trace += f"\nGuidelines: {'; '.join(d.guidelines)}"
    return "\n\n".join([*parts, f"## {t['trace']}\n{trace}\nReference: {reference(item['id'])}"])


def build_tickets(items: list[db.Row], retired: list[db.Row], mapping: Mapping) -> list[Ticket]:
    """What a publication would do now: create, update changed tickets, close abandoned ones. Parents come first."""
    order = {"epic": 0, "enabler": 1, "spike": 1, "story": 2} | ({"subtask": 3} if mapping.subtasks == "issues" else {})
    tickets: list[Ticket] = []
    for item in sorted((i for i in items if i["type"] in order), key=lambda i: order[i["type"]]):
        number = item["ticket_number"]
        if item["status"] == "rejected" and number and item["published_hash"] != "closed":
            tickets.append(Ticket(action="close", item_id=item["id"], key=item["key"], number=number,
                                  title=_neutral(item["data"]["title"])))
        if item["status"] != "approved":
            continue
        children = [s for s in items if s["parent_key"] == item["key"] and s["type"] == "subtask"
                    and s["status"] != "rejected"] if mapping.subtasks == "checklist" else []
        ticket = Ticket(action="update" if number else "create", item_id=item["id"], key=item["key"],
                        parent_key=item["parent_key"], number=number, title=_neutral(item["data"]["title"]),
                        body=ticket_body(item, children), issue_type=mapping.issue_types.get(item["type"]),
                        labels=mapping.labels(item["type"], ItemData.model_validate(item["data"])))
        if ticket.digest != item["published_hash"]:
            tickets.append(ticket)
    return tickets + [Ticket(action="close", number=r["ticket_number"], title=_neutral(r["title"])) for r in retired]


async def pending_tickets(project_id: str, items: list[db.Row]) -> list[Ticket]:
    retired = await db.fetch("SELECT ticket_number, title FROM retired_tickets WHERE project_id = %s AND NOT closed"
                             " ORDER BY id", project_id)
    return build_tickets(items, retired, await get_mapping(project_id))


async def get_mapping(project_id: str) -> Mapping:
    row = await db.fetch_one("SELECT mapping FROM projects WHERE id = %s", project_id)
    return Mapping.model_validate(row["mapping"] if row else {})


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


class _GitHub:
    """The few MCP tools this app may use, limited to the configured repository."""

    def __init__(self, tools: list[BaseTool], owner: str, repo: str) -> None:
        self._tools = {t.name: t for t in tools}
        self._target = {"owner": owner, "repo": repo}

    async def write(self, key: str, **arguments: Any) -> tuple[int, str]:
        await record("tool_call", tool="github.issue_write", item=key, arguments=arguments)
        answer = _text(await self._tools["issue_write"].ainvoke({**self._target, **arguments}))
        await record("tool_result", tool="github.issue_write", item=key, result=answer[:2000])
        return parse_issue(answer)

    async def labels(self, number: int) -> list[str]:
        answer = _text(await self._tools["issue_read"].ainvoke({**self._target, "method": "get_labels",
                                                                 "issue_number": number}))
        data = json.loads(answer)
        found = data.get("labels", []) if isinstance(data, dict) else data
        return [label["name"] if isinstance(label, dict) else str(label) for label in found]

    async def ensure_labels(self, wanted: set[str]) -> None:
        """Create the missing labels of the approved preview. GitHub refuses a sub-issue whose label does not exist."""
        known: set[str] = set()
        cursor: str | None = None
        while True:
            page = json.loads(_text(await self._tools["list_label"].ainvoke(
                {**self._target, "perPage": 100, **({"after": cursor} if cursor else {})})))
            known |= {label["name"].lower() for label in page.get("labels") or []}
            info = page.get("pageInfo") or {}
            cursor = info.get("endCursor")
            if not info.get("hasNextPage") or not cursor:
                break
        for name in sorted(n for n in wanted if n.lower() not in known):
            await record("tool_call", tool="github.label_write", arguments={"method": "create", "name": name})
            answer = _text(await self._tools["label_write"].ainvoke(
                {**self._target, "method": "create", "name": name, "color": "c5def5"}))
            await record("tool_result", tool="github.label_write", result=answer[:500])

    async def existing(self) -> dict[str, tuple[int, str]]:
        """Tickets already in the repository, by reference. Finds one created just before a crash."""
        found: dict[str, tuple[int, str]] = {}
        cursor: str | None = None
        for _ in range(20):
            page = json.loads(_text(await self._tools["list_issues"].ainvoke({
                **self._target, "perPage": 100, "fields": ["number", "body"], **({"after": cursor} if cursor else {})})))
            for issue in page.get("issues") or []:
                for mark in re.findall(r"apm-[0-9a-f-]{36}", issue.get("body") or ""):
                    url = f"https://github.com/{self._target['owner']}/{self._target['repo']}/issues/{issue['number']}"
                    found[mark] = (issue["number"], url)
            info = page.get("pageInfo") or {}
            cursor = info.get("endCursor")
            if not info.get("hasNextPage") or not cursor:
                break
        return found


async def publish(tickets: list[Ticket], done: Callable[[Ticket, int, str], None]) -> None:
    """Apply the approved preview. Called only by the graph node that follows the approval."""
    s = get_settings()
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", s.github_repo) or not s.github_token:
        raise PublishError("Set GITHUB_REPO (owner/name) and GITHUB_TOKEN in .env first.")
    owner, repo = s.github_repo.split("/")
    command, *args = shlex.split(s.github_mcp_command)
    client = MultiServerMCPClient({"github": {
        "transport": "stdio", "command": command, "args": args,
        "env": {"GITHUB_PERSONAL_ACCESS_TOKEN": s.github_token}}})
    mapping = await get_mapping(str(get_context().project_id))
    error: PublishError | None = None  # raised after the session closes, which would otherwise wrap it
    async with client.session("github") as session:
        github = _GitHub(await load_mcp_tools(session), owner, repo)
        try:
            existing = await github.existing() if any(t.action == "create" for t in tickets) else {}
            await github.ensure_labels({label for t in tickets for label in t.labels})
            for ticket in tickets:
                result = await _apply(github, ticket, mapping, existing)
                if result:
                    done(ticket, *result)
        except (PublishError, ToolException, json.JSONDecodeError) as exc:
            error = PublishError(str(exc))
    if error:
        raise error


async def _apply(github: _GitHub, ticket: Ticket, mapping: Mapping,
                 existing: dict[str, tuple[int, str]]) -> tuple[int, str] | None:
    """Write one ticket and save its number at once, so a restart never writes it twice."""
    if ticket.action == "close":
        assert ticket.number
        result = await github.write(ticket.key, method="update", issue_number=ticket.number, state="closed",
                                    state_reason="not_planned")
        await db.execute("UPDATE retired_tickets SET closed = true WHERE project_id = %s AND ticket_number = %s",
                         get_context().project_id, ticket.number)
        await db.execute("UPDATE backlog_items SET published_hash = 'closed' WHERE id = %s", ticket.item_id)
        return result
    row = await db.fetch_one(
        "SELECT i.ticket_number, i.published_hash, p.ticket_number AS parent FROM backlog_items i"
        " LEFT JOIN backlog_items p ON p.id = i.parent_id WHERE i.id = %s", ticket.item_id)
    if not row or row["published_hash"] == ticket.digest:
        return None
    fields: dict[str, Any] = {"title": ticket.title, "body": ticket.body, "labels": ticket.labels}
    if ticket.issue_type:
        fields["type"] = ticket.issue_type
    known = existing.get(reference(str(ticket.item_id)))
    number = row["ticket_number"] or (known[0] if known else None)
    if number:
        kept = [label for label in await github.labels(number) if not mapping.manages(label)]
        reopen = {"state": "open"} if row["published_hash"] == "closed" else {}
        result = await github.write(ticket.key, method="update", issue_number=number,
                                    **{**fields, "labels": ticket.labels + kept}, **reopen)
    else:
        parent = {"parent_issue_number": row["parent"]} if mapping.link_parents and row["parent"] else {}
        result = await github.write(ticket.key, method="create", **fields, **parent)
    await db.execute("UPDATE backlog_items SET ticket_number = %s, ticket_url = %s, published_hash = %s WHERE id = %s",
                     *result, ticket.digest, ticket.item_id)
    return result


def to_json(tickets: list[Ticket]) -> list[dict[str, Any]]:
    return [t.model_dump() for t in tickets]
