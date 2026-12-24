"""Split parsed blocks into chunks that never cross a section boundary (ING-2)."""
from dataclasses import dataclass

from app.ingestion.parser import Block


@dataclass
class Chunk:
    section: str  # "3 Bookings > 3.1 Create a booking"
    content: str


def chunk(blocks: list[Block], max_chars: int = 1500) -> list[Chunk]:
    chunks: list[Chunk] = []
    path: list[tuple[int, str]] = []
    buffer = ""

    def flush() -> None:
        nonlocal buffer
        if buffer.strip():
            chunks.append(Chunk(" > ".join(t for _, t in path if t != title) or "Introduction", buffer.strip()))
        buffer = ""

    # A single top-level heading is the document title: repeating it in every section name adds nothing.
    tops = [b.text for b in blocks if b.kind == "heading" and b.level == 1]
    title = tops[0] if len(tops) == 1 and any(b.kind == "heading" and b.level > 1 for b in blocks) else None
    for block in blocks:
        if block.kind == "heading":
            flush()
            path = [p for p in path if p[0] < block.level] + [(block.level, block.text)]
            continue
        for part in _split(block, max_chars):
            if len(buffer) + len(part) + 2 > max_chars:
                flush()
            buffer += part + "\n\n"
    flush()
    return chunks


def _split(block: Block, max_chars: int) -> list[str]:
    """Cut an oversized block by lines. Table parts all repeat the header row."""
    if len(block.text) <= max_chars:
        return [block.text]
    lines = block.text.split("\n")
    header = "\n".join(lines[:2]) + "\n" if block.kind == "table" else ""
    pieces = [line[i:i + max_chars] for line in (lines[2:] if header else lines)
              for i in range(0, max(len(line), 1), max_chars)]
    parts, current = [], ""
    for line in pieces:
        if current and len(header) + len(current) + len(line) > max_chars:
            parts.append(header + current.rstrip())
            current = ""
        current += line + "\n"
    return [*parts, header + current.rstrip()]
