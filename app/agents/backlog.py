"""Backlog Generator (BKL-1 to BKL-4)."""
import re
from collections.abc import Sequence

from app.agents.guidelines import Guidelines, retrieve_guidelines
from app.agents.schemas import (
    Analysis,
    EpicOut,
    Item,
    ItemData,
    PlacementOut,
    PlanOut,
    Requirement,
    SpikeOut,
    StoriesOut,
    StoryOut,
)
from app.interactions import record
from app.llm import InvalidOutput, structured
from app.logs import log
from app.prompts import prompt
from app.security import fence


def _requirements_text(requirements: list[Requirement]) -> str:
    return "\n".join(f"{r.id} [{r.kind}] {r.title}: {r.description}" for r in requirements)


def _context(analysis: Analysis, answers: list[tuple[str, str]], facts: list[str]) -> str:
    text = f"Project: {analysis.summary[:600]}\nPersonas: " + ", ".join(p.name for p in analysis.personas)
    if answers:
        text += "\n\nClient's answers to our questions:\n" + "\n".join(f"- {q} -> {a}" for q, a in answers)
    if facts:
        text += "\n\nKnown preferences and project facts:\n" + "\n".join(f"- {f}" for f in facts)
    return text


def _unknown(ids: list[str], allowed: set[str], where: str) -> list[str]:
    return [f"{where}: requirement id '{i}' does not exist here" for i in ids if i not in allowed]


async def _place_forgotten(draft: PlanOut, missing: list[Requirement], language: str) -> PlanOut:
    """A small model may forget the same requirements at every attempt. Asking only where they belong is easier."""
    def check(o: PlacementOut) -> list[str]:
        good = {p.requirement_id for p in o.placements if 1 <= p.epic_number <= len(draft.epics)}
        return [f"{r.id} needs an epic_number from 1 to {len(draft.epics)}" for r in missing if r.id not in good]

    epics = "\n".join(f"{n}. {e.title}: {e.description}" for n, e in enumerate(draft.epics, 1))
    out = await structured("backlog", PlacementOut, prompt("placement", language),
                           fence(f"Epics:\n{epics}\n\nRequirements to place:\n{_requirements_text(missing)}"), check=check)
    epic_of = {p.requirement_id: p.epic_number for p in out.placements if 1 <= p.epic_number <= len(draft.epics)}
    for r in missing:
        draft.epics[epic_of[r.id] - 1].requirement_ids.append(r.id)
    log("forgotten_requirements_placed", count=len(missing))
    return draft


async def plan(analysis: Analysis, answers: list[tuple[str, str]], open_questions: list[str], facts: list[str],
               language: str) -> list[Item]:
    """Epics, enablers and spikes. Every functional requirement must land in an epic."""
    usable = [r for r in analysis.requirements if r.kind != "out_of_scope"]
    allowed, functional = {r.id for r in usable}, {r.id for r in usable if r.kind == "functional"}
    guide = await retrieve_guidelines("epics grouping stories", "technical enabler", "spike for an unknown", per_query=1)

    drafts: list[PlanOut] = []  # the last plan whose only fault is to forget requirements

    def forgotten(o: PlanOut) -> list[str]:
        return sorted(functional - {i for e in o.epics for i in e.requirement_ids})

    def check(o: PlanOut) -> list[str]:
        planned: list[EpicOut | SpikeOut] = [*o.epics, *o.enablers, *o.spikes]
        errors = [e for x in planned for e in _unknown(x.requirement_ids, allowed, x.title)]
        errors += [f"epic '{e.title}' has no requirement_ids" for e in o.epics if not e.requirement_ids]
        if not errors:
            drafts[:] = [o]
        return errors + [f"{i} is not covered by any epic" for i in forgotten(o)]

    questions = "\n".join(f"- {q}" for q in open_questions) or "none"
    excluded = "\n".join(f"- {r.title}" for r in analysis.requirements if r.kind == "out_of_scope") or "none"
    try:
        out = await structured(
            "backlog", PlanOut, prompt("epics", language),
            f"Guidelines:\n{guide.text}\n\n" + fence(
                f"{_context(analysis, answers, facts)}\n\nRequirements:\n{_requirements_text(usable)}\n\n"
                f"Out of scope:\n{excluded}\n\nQuestions still open:\n{questions}"), check=check)
    except InvalidOutput:
        if not drafts:
            raise
        missing = forgotten(drafts[0])
        out = await _place_forgotten(drafts[0], [r for r in usable if r.id in missing], language)
    # Every item must be traceable (BKL-3). An optional item linked to nothing is left out, not worth failing the run.
    optional: list[EpicOut | SpikeOut] = [*out.enablers, *out.spikes]
    unlinked = [x.title for x in optional if not x.requirement_ids]
    if unlinked:
        log("unlinked_items_left_out", count=len(unlinked))
        await record("output", type="left_out", reason="no requirement", titles=unlinked)
    sections = {r.id: r.section for r in analysis.requirements}

    def data(title: str, description: str, ids: list[str], refs: list[str]) -> ItemData:
        return ItemData(title=title[:250], description=description, requirement_ids=list(dict.fromkeys(ids)),
                        sections=list(dict.fromkeys(sections[i] for i in ids)), guidelines=guide.resolve(refs))

    items = [Item(key=f"E{i}", type="epic", data=data(e.title, e.description, e.requirement_ids, e.guidelines))
             for i, e in enumerate(out.epics, 1)]
    items += [Item(key=f"N{i}", type="enabler", data=data(e.title, e.description, e.requirement_ids, e.guidelines))
              for i, e in enumerate((e for e in out.enablers if e.requirement_ids), 1)]
    return items + [Item(key=f"K{i}", type="spike", data=data(s.title, s.question, s.requirement_ids, s.guidelines))
                    for i, s in enumerate((s for s in out.spikes if s.requirement_ids), 1)]


def _strip(text: str, *prefixes: str) -> str:
    """Models often repeat the words of the template; remove them so the sentence reads once."""
    text = re.sub(rf"^(?:{'|'.join(prefixes)})\b[\s,:]*", "", text.strip(), flags=re.IGNORECASE)
    return text.rstrip(" .")


def check_stories(stories: Sequence[StoryOut], allowed: set[str], must_cover: set[str]) -> list[str]:
    errors = [e for s in stories for e in _unknown(s.requirement_ids, allowed, s.title)]
    errors += [f"story '{s.title}' needs a criterion with negative=true" for s in stories
               if s.needs_negative_case and not any(c.negative for c in s.acceptance_criteria)]
    covered = {i for s in stories for i in s.requirement_ids}
    return errors + [f"{i} is not covered by any story" for i in sorted(must_cover - covered)]


async def stories(epic: Item, first_number: int, analysis: Analysis, answers: list[tuple[str, str]],
                  facts: list[str], language: str) -> list[Item]:
    """Stories and sub-tasks of one epic."""
    wanted = [r for r in analysis.requirements if r.id in epic.data.requirement_ids]
    allowed = {r.id for r in wanted}
    guide = await retrieve_guidelines("user story format persona goal benefit", "acceptance criteria Given When Then",
                                      "negative cases", "story points reference sizes", "MoSCoW priority", per_query=1)
    out = await structured(
        "backlog", StoriesOut, prompt("stories", language),
        f"Guidelines:\n{guide.text}\n\n" + fence(
            f"{_context(analysis, answers, facts)}\n\nEpic: {epic.data.title}\n{epic.data.description}\n\n"
            f"Requirements of the epic:\n{_requirements_text(wanted)}"),
        check=lambda o: check_stories(o.stories, allowed, {r.id for r in wanted if r.kind == "functional"}))
    items: list[Item] = []
    for number, story in enumerate(out.stories, first_number):
        items += to_items(story, f"S{number}", epic.key, analysis, guide, language)
    return items


def to_items(story: StoryOut, key: str, parent_key: str | None, analysis: Analysis, guide: Guidelines,
             language: str) -> list[Item]:
    """The story and its sub-tasks, with the sections found through the requirements."""
    sections = {r.id: r.section for r in analysis.requirements}
    ids = list(dict.fromkeys(story.requirement_ids))
    origin = ItemData(title=story.title[:250], requirement_ids=ids, language="fr" if language == "French" else "en",
                      sections=list(dict.fromkeys(sections[i] for i in ids if i in sections)))
    item = Item(key=key, parent_key=parent_key, type="story", data=origin.model_copy(update={
        "persona": _strip(story.persona, "as an", "as a", "an", "a", "en tant que", "un", "une"),
        "goal": _strip(story.goal, "i want", "je veux"), "benefit": _strip(story.benefit, "so that", "afin de"),
        "acceptance_criteria": story.acceptance_criteria, "guidelines": guide.resolve(story.guidelines),
        "points": story.points, "points_reason": story.points_reason,
        "priority": story.priority, "priority_reason": story.priority_reason}))
    return [item] + [Item(key=f"{key}.{i}", parent_key=key, type="subtask",
                          data=origin.model_copy(update={"title": t[:250]}))
                     for i, t in enumerate(story.subtasks, 1) if t.strip()]
