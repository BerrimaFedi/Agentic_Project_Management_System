"""Export of the backlog to JSON, CSV or Markdown (BKL-8)."""
import csv
import io
import json

from app import db
from app.agents.schemas import ItemData
from app.agents.ticketing import HEADINGS

COLUMNS = ["key", "parent", "type", "status", "title", "text", "acceptance_criteria", "points", "priority",
           "requirements", "sections", "ticket"]


def to_json(items: list[db.Row]) -> str:
    fields = ("key", "parent_key", "type", "status", "data", "ticket_number", "ticket_url")
    return json.dumps([{f: item[f] for f in fields} for item in items], ensure_ascii=False, indent=2)


def _cell(value: object) -> str:
    """A spreadsheet runs a cell that starts like a formula. The text comes from a document, so it is made harmless."""
    text = "" if value is None else str(value)
    return f"'{text}" if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text


def _criteria(d: ItemData, mark: str = "") -> list[str]:
    t = HEADINGS[d.language]
    return [f"{mark}{t['given']}{mark} {c.given} {mark}{t['when']}{mark} {c.when} {mark}{t['then']}{mark} {c.then}"
            + (f" ({t['negative']})" if c.negative else "") for c in d.acceptance_criteria]


def to_csv(items: list[db.Row]) -> str:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(COLUMNS)
    for item in items:
        d = ItemData.model_validate(item["data"])
        writer.writerow(map(_cell, [
            item["key"], item["parent_key"], item["type"], item["status"], d.title, d.sentence or d.description,
            "\n".join(_criteria(d)), d.points, d.priority, ", ".join(d.requirement_ids), "; ".join(d.sections),
            item["ticket_url"]]))
    return "\ufeff" + out.getvalue()  # the first character tells Excel that the text is UTF-8


def to_markdown(items: list[db.Row]) -> str:
    lines = ["# Product backlog"]

    def add(item: db.Row, level: int) -> None:
        d = ItemData.model_validate(item["data"])
        if item["type"] == "subtask":
            lines.append(f"- [ ] {item['key']} {d.title}")
            return
        lines.extend(["", f"{'#' * level} {item['key']} {d.title}", "", f"_{item['type']}, {item['status']}_"])
        if d.sentence or d.description:
            lines.extend(["", d.sentence or d.description])
        if d.acceptance_criteria:
            lines.extend(["", f"**{HEADINGS[d.language]['criteria']}**", "", *(f"- {c}" for c in _criteria(d, "**"))])
        if d.points and d.priority:
            lines.extend(["", f"{d.points} points ({d.points_reason}), {d.priority} ({d.priority_reason})"])
        lines.extend(["", f"{', '.join(d.requirement_ids)}: {'; '.join(d.sections)}"])
        children = [i for i in items if i["parent_key"] == item["key"]]
        if children and children[0]["type"] == "subtask":
            lines.append("")
        for child in children:
            add(child, level + 1)

    for item in items:
        if not item["parent_key"]:
            add(item, 2)
    return "\n".join(lines) + "\n"


FORMATS = {"json": (to_json, "application/json"), "csv": (to_csv, "text/csv"), "md": (to_markdown, "text/markdown")}
