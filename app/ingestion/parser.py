"""PDF, DOCX and Markdown to one list of blocks: headings, paragraphs and tables (ING-1, ING-2)."""
import io
import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any, Literal

import docx
import pdfplumber
from docx.table import Table
from docx.text.paragraph import Paragraph

SUPPORTED = (".pdf", ".docx", ".md", ".markdown")
_NUMBERED = re.compile(r"^(\d+(?:\.\d+)*)[.)]?\s+(\S.{0,110})$")


class ParseError(ValueError):
    """The file cannot be read. The message is shown to the user."""


@dataclass
class Block:
    kind: Literal["heading", "text", "table"]
    text: str
    level: int = 0


def parse(filename: str, data: bytes) -> list[Block]:
    name = filename.lower()
    try:
        if name.endswith(".pdf"):
            blocks = _parse_pdf(data)
        elif name.endswith(".docx"):
            blocks = _parse_docx(data)
        elif name.endswith((".md", ".markdown")):
            blocks = _parse_markdown(data.decode("utf-8-sig"))
        else:
            raise ParseError("Unsupported file type. Use PDF, DOCX or Markdown.")
    except ParseError:
        raise
    except Exception as exc:
        raise ParseError(f"The file could not be read as {name.rsplit('.', 1)[-1].upper()}.") from exc
    if not any(b.text.strip() for b in blocks):
        raise ParseError("No text found. Scanned documents are not supported.")
    return blocks


def table_to_markdown(rows: list[list[str | None]]) -> str:
    cleaned = [[re.sub(r"\s+", " ", c or "").strip().replace("|", "\\|") for c in row] for row in rows]
    cleaned = [row for row in cleaned if any(row)]
    if not cleaned:
        return ""
    width = max(len(r) for r in cleaned)
    lines = ["| " + " | ".join(r + [""] * (width - len(r))) + " |" for r in cleaned]
    lines.insert(1, "|" + "---|" * width)
    return "\n".join(lines)


def _parse_markdown(text: str) -> list[Block]:
    blocks: list[Block] = []
    buffer: list[str] = []
    kind: Literal["text", "table"] = "text"
    in_code = False

    def flush() -> None:
        if "\n".join(buffer).strip():
            blocks.append(Block(kind, "\n".join(buffer).strip()))
        buffer.clear()

    for line in text.splitlines():
        if line.strip().startswith("```"):
            in_code = not in_code
        heading = None if in_code else re.match(r"^(#{1,6})\s+(.+?)\s*#*$", line)
        if heading:
            flush()
            blocks.append(Block("heading", heading[2], len(heading[1])))
            continue
        line_kind: Literal["text", "table"] = "table" if not in_code and line.lstrip().startswith("|") else "text"
        if line_kind != kind or (not line.strip() and not in_code):
            flush()
            kind = line_kind
        buffer.append(line)
    flush()
    return blocks


def _parse_docx(data: bytes) -> list[Block]:
    blocks: list[Block] = []
    for item in docx.Document(io.BytesIO(data)).iter_inner_content():
        if isinstance(item, Table):
            blocks.append(Block("table", table_to_markdown([[c.text for c in row.cells] for row in item.rows])))
        elif isinstance(item, Paragraph) and item.text.strip():
            style = (item.style.name or "") if item.style else ""
            match = re.match(r"(?:Heading|Titre) (\d)", style)
            if match or style in ("Title", "Titre"):
                blocks.append(Block("heading", item.text.strip(), int(match[1]) if match else 1))
            else:
                prefix = "- " if style.startswith("List") else ""
                blocks.append(Block("text", prefix + item.text.strip()))
    return blocks


def _parse_pdf(data: bytes) -> list[Block]:
    """PDF has no structure, so headings are deduced from font size, bold text and numbering."""
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        pages = [list(_pdf_page(page)) for page in pdf.pages]
    lines = [item for page in pages for item in page if item["kind"] == "line"]
    if not lines:
        return []
    sizes: Counter[float] = Counter()
    for line in lines:
        sizes[line["size"]] += len(line["text"])
    body = sizes.most_common(1)[0][0]
    larger = sorted({ln["size"] for ln in lines if ln["size"] > body + 0.8}, reverse=True)
    # The same line at the top or bottom of most pages is a running header or footer.
    edges = Counter(re.sub(r"\d+", "#", p[i]["text"]) for p in pages for i in {0, len(p) - 1}
                    if p and p[i]["kind"] == "line")
    repeated = {t for t, n in edges.items() if len(pages) > 2 and n > len(pages) / 2}

    blocks: list[Block] = []
    for page in pages:
        previous_bottom: float | None = None
        for item in page:
            text = item["text"]
            if item["kind"] == "table":
                blocks.append(Block("table", text))
                previous_bottom = None
                continue
            if re.sub(r"\d+", "#", text) in repeated or re.fullmatch(r"(Page\s*)?\d+(\s*(/|of|sur)\s*\d+)?", text):
                continue
            numbered = _NUMBERED.match(text)
            big = item["size"] > body + 0.8 and len(text) < 150
            if big or (numbered and item["bold"]):
                level = numbered[1].count(".") + 1 if numbered else min(larger.index(item["size"]) + 1, 6) if big else 2
                blocks.append(Block("heading", text, level))
                previous_bottom = None
                continue
            gap = item["top"] - previous_bottom if previous_bottom is not None else None
            if gap is not None and gap < item["size"] * 0.8 and blocks and blocks[-1].kind == "text":
                blocks[-1].text += "\n" + text
            else:
                blocks.append(Block("text", text))
            previous_bottom = item["bottom"]
    return blocks


def _pdf_page(page: Any) -> Iterator[dict[str, Any]]:
    """Lines and tables of a page in reading order."""
    tables = page.find_tables()
    items: list[dict[str, Any]] = []
    for table in tables:
        text = table_to_markdown(table.extract())
        if text:
            items.append({"kind": "table", "text": text, "top": table.bbox[1]})

    def outside(obj: dict[str, Any]) -> bool:
        x, y = (obj["x0"] + obj["x1"]) / 2, (obj["top"] + obj["bottom"]) / 2
        return not any(b[0] <= x <= b[2] and b[1] <= y <= b[3] for b in (t.bbox for t in tables))

    for line in page.filter(outside).extract_text_lines():
        chars = line["chars"]
        items.append({
            "kind": "line", "text": line["text"].strip(), "top": line["top"], "bottom": line["bottom"],
            "size": round(Counter(round(c["size"], 1) for c in chars).most_common(1)[0][0], 1),
            "bold": sum("bold" in c["fontname"].lower() for c in chars) > len(chars) / 2,
        })
    return iter(sorted((i for i in items if i["text"]), key=lambda i: i["top"]))
