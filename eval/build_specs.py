"""Create the DOCX and PDF specifications from their Markdown sources: python -m eval.build_specs"""
from pathlib import Path

import docx
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Flowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.ingestion.parser import Block, parse

ROOT = Path(__file__).parent


def rows(table: Block) -> list[list[str]]:
    lines = [line for i, line in enumerate(table.text.split("\n")) if i != 1]
    return [[cell.strip() for cell in line.strip("| ").split("|")] for line in lines]


def to_docx(blocks: list[Block], path: Path) -> None:
    document = docx.Document()
    for block in blocks:
        if block.kind == "heading":
            document.add_heading(block.text, block.level)
        elif block.kind == "table":
            data = rows(block)
            table = document.add_table(rows=len(data), cols=len(data[0]), style="Table Grid")
            for r, line in enumerate(data):
                for c, text in enumerate(line):
                    table.cell(r, c).text = text
        else:
            for line in block.text.split("\n"):
                bullet = line.startswith("- ")
                document.add_paragraph(line.removeprefix("- "), style="List Bullet" if bullet else None)
    document.save(str(path))


def to_pdf(blocks: list[Block], path: Path) -> None:
    styles = getSampleStyleSheet()
    story: list[Flowable] = []
    for block in blocks:
        if block.kind == "heading":
            story.append(Paragraph(block.text, styles[f"Heading{min(block.level, 4)}"]))
        elif block.kind == "table":
            story += [Table(rows(block), style=TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.grey)])), Spacer(1, 8)]
        else:
            story += [Paragraph(line, styles["BodyText"]) for line in block.text.split("\n")]
    SimpleDocTemplate(str(path), title=blocks[0].text).build(story)


if __name__ == "__main__":
    for name, convert, suffix in (("03-cantine", to_docx, ".docx"), ("04-field-service", to_pdf, ".pdf")):
        source = ROOT / "sources" / f"{name}.md"
        convert(parse(source.name, source.read_bytes()), ROOT / "specs" / f"{name}{suffix}")
