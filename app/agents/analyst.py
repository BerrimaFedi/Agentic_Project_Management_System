"""Analyst and Critic (ANA-1 to ANA-3)."""
import re

from app.agents.guidelines import retrieve_guidelines
from app.agents.schemas import (
    Analysis,
    ChecklistItem,
    CritiqueOut,
    Issue,
    IssueOut,
    Problem,
    ProfileOut,
    RefineOut,
    Requirement,
    RequirementOut,
)
from app.llm import structured
from app.prompts import prompt
from app.rag.embeddings import embed
from app.rag.index import Hit
from app.security import fence

BATCH_CHARS = 8000  # keeps a call under the 8,000 tokens/minute of the free tier


def refs_of(chunks: list[Hit]) -> dict[str, Hit]:
    return {f"C{i}": c for i, c in enumerate(chunks, 1)}


def render(refs: dict[str, Hit]) -> str:
    return "\n\n".join(f"[{ref}] Section: {c.section}\n{c.content}" for ref, c in refs.items())


def batches(refs: dict[str, Hit], size: int = BATCH_CHARS) -> list[dict[str, Hit]]:
    result: list[dict[str, Hit]] = [{}]
    used = 0
    for ref, c in refs.items():
        length = len(c.content) + len(c.section) + 20
        if result[-1] and used + length > size:
            result.append({})
            used = 0
        result[-1][ref] = c
        used += length
    return result


def _clean(ref: str) -> str:
    match = re.search(r"C\d+", ref)
    return match[0] if match else ref


def _bad_refs(items: list[RequirementOut], issues: list[IssueOut], refs: dict[str, Hit]) -> list[str]:
    errors = [f"requirement '{r.title}': source '{r.source}' does not exist" for r in items
              if _clean(r.source) not in refs]
    return errors + [f"issue '{i.question[:60]}': source '{s}' does not exist" for i in issues for s in i.sources
                     if _clean(s) not in refs]


_NUMBER = re.compile(r"\d+(?:[.,\s]\d{3})*(?:[.,]\d+)?")


def _numbers(text: str) -> set[str]:
    return {re.sub(r"[.,\s]", "", n).lstrip("0") for n in _NUMBER.findall(text)}


def invented_numbers(items: list[RequirementOut], refs: dict[str, Hit]) -> list[str]:
    """A figure that is nowhere in the specification was made up: it must become a question instead."""
    known = _numbers(" ".join(c.content for c in refs.values()))
    return [f"requirement '{r.title}': the figure {n} is not in the specification. Do not invent it; "
            "ask a question about it if it matters" for r in items for n in sorted(_numbers(r.description) - known)]


def _readable(text: str, refs: dict[str, Hit]) -> str:
    """Replace internal references such as C6 by the section name the user knows."""
    return re.sub(r"\bC\d+\b", lambda m: f"section '{refs[m[0]].section.split(' > ')[-1]}'" if m[0] in refs else m[0], text)


def _to_issue(key: str, issue: IssueOut, refs: dict[str, Hit]) -> Issue:
    sections = list(dict.fromkeys(refs[_clean(s)].section for s in issue.sources))
    return Issue(key=key, kind=issue.kind, problem=_readable(issue.problem, refs),
                 question=_readable(issue.question, refs), sections=sections)


async def extract(chunks: list[Hit], batch_index: int, analysis: Analysis, language: str) -> Analysis:
    """Add what one part of the specification says to the analysis."""
    refs = refs_of(chunks)
    batch = batches(refs)[batch_index]
    guide = await retrieve_guidelines("ambiguous or missing requirements", "functional and non-functional requirement")
    out = await structured(
        "analyst", ProfileOut, prompt("analyst", language),
        f"Guidelines:\n{guide.text}\n\nSpecification part {batch_index + 1}:\n{fence(render(batch))}",
        check=lambda o: _bad_refs(o.requirements, o.issues, batch) + invented_numbers(o.requirements, refs)
        + ([] if o.requirements or len(batches(refs)) > 1 else ["No requirement was extracted."]))
    result = analysis.model_copy(deep=True)
    result.summary = (result.summary + " " + out.summary).strip()
    result.goals = list(dict.fromkeys(result.goals + out.goals))
    known = {p.name.lower() for p in result.personas}
    result.personas += [p for p in out.personas if p.name.lower() not in known]
    _add(result, out.requirements, out.issues, refs)
    result.guidelines = list(dict.fromkeys(result.guidelines + list(guide.names.values())))
    return result


def _add(result: Analysis, requirements: list[RequirementOut], issues: list[IssueOut], refs: dict[str, Hit]) -> None:
    number = max((int(r.id[2:]) for r in result.requirements), default=0)
    for i, r in enumerate(requirements, number + 1):
        result.requirements.append(Requirement(id=f"R-{i:03}", kind=r.kind, title=r.title, description=r.description,
                                               section=refs[_clean(r.source)].section))
    count = max((int(q.key[1:]) for q in result.issues), default=0)
    result.issues += [_to_issue(f"Q{i}", q, refs) for i, q in enumerate(issues, count + 1)]


def summary_text(analysis: Analysis) -> str:
    lines = [f"{r.id} [{r.kind}] ({r.section}) {r.title}: {r.description}" for r in analysis.requirements]
    return "\n".join(lines + [f"{q.key} [{q.kind}] {q.question}" for q in analysis.issues])


def _spec_excerpt(refs: dict[str, Hit], analysis: Analysis, budget: int) -> str:
    """Sections no requirement cites come first: that is where something was probably missed."""
    cited = {r.section for r in analysis.requirements}
    ordered = sorted(refs, key=lambda k: refs[k].section in cited)
    chosen: list[str] = []
    for ref in ordered:
        length = len(refs[ref].content) + len(refs[ref].section) + 20
        if length <= budget:
            chosen.append(ref)
            budget -= length
    return render({ref: refs[ref] for ref in refs if ref in chosen})


async def critique(chunks: list[Hit], analysis: Analysis, language: str) -> tuple[list[ChecklistItem], list[Problem]]:
    refs = refs_of(chunks)
    text = summary_text(analysis)
    out = await structured(
        "critic", CritiqueOut, prompt("critic", language),
        f"Analysis:\n{fence(text)}\n\nSpecification:\n{fence(_spec_excerpt(refs, analysis, max(3000, 12000 - len(text))))}")
    checklist = [ChecklistItem(item=name, **value) for name, value in out.checklist.model_dump().items()]
    return checklist, out.problems[:8]


async def new_questions(issues: list[IssueOut], existing: list[Issue], threshold: float = 0.8) -> list[IssueOut]:
    """Drop questions that mean the same as one already asked (the vectors are normalised)."""
    kept: list[IssueOut] = []
    if not issues:
        return kept
    vectors = await embed([q.question for q in existing] + [q.question for q in issues])
    seen, candidates = vectors[:len(existing)], vectors[len(existing):]
    for issue, vector in zip(issues, candidates, strict=True):
        if all(sum(a * b for a, b in zip(vector, other, strict=True)) < threshold for other in seen):
            kept.append(issue)
            seen.append(vector)
    return kept


async def refine(chunks: list[Hit], analysis: Analysis, problems: list[Problem], language: str) -> Analysis:
    refs = refs_of(chunks)
    ids = {r.id for r in analysis.requirements}

    def check(o: RefineOut) -> list[str]:
        unknown = [i for i in [u.id for u in o.update] + o.remove if i not in ids]
        changed = [*o.add, *o.update]
        return _bad_refs(changed, o.add_issues, refs) + invented_numbers(changed, refs) + [
            f"id '{i}' does not exist" for i in unknown]

    text = summary_text(analysis)
    remarks = "\n".join(f"- {p.target}: {p.instruction}" for p in problems)
    out = await structured(
        "analyst", RefineOut, prompt("analyst_refine", language),
        f"Critic's remarks:\n{fence(remarks)}\n\nCurrent analysis:\n{fence(text)}\n\n"
        f"Specification:\n{fence(_spec_excerpt(refs, analysis, max(3000, 11000 - len(text))))}", check=check)
    result = analysis.model_copy(deep=True)
    changed = {u.id: u for u in out.update}
    result.requirements = [
        Requirement(id=r.id, kind=u.kind, title=u.title, description=u.description, section=refs[_clean(u.source)].section)
        if (u := changed.get(r.id)) else r
        for r in result.requirements if r.id not in out.remove]
    _add(result, out.add, await new_questions(out.add_issues, result.issues), refs)
    return result
