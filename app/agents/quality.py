"""Quality gate: Definition of Ready checked by code, INVEST checked by the Critic (BKL-6)."""
import re

from app import projects
from app.agents.backlog import check_stories, to_items
from app.agents.guidelines import retrieve_guidelines
from app.agents.schemas import Analysis, Item, Quality, ReviewOut, RewriteOut
from app.context import get_context
from app.llm import structured
from app.prompts import prompt
from app.rag.index import project_chunks
from app.security import fence, invented_quantities, numbers

INVEST = ("independent", "negotiable", "valuable", "estimable", "small", "testable")
MAX_REWRITES = 5  # stories rewritten in one call; the others stay flagged for the user
_VAGUE = re.compile(
    r"\b(fast|quickly|easy|easily|user-friendly|intuitive|appropriate|properly|as needed|etc|"
    r"rapide|rapidement|facile|facilement|convivial|intuitif|appropri[ée]e?|correctement)\b", re.IGNORECASE)


def story_text(item: Item) -> str:
    d = item.data
    criteria = "\n".join(f"  - Given {c.given} When {c.when} Then {c.then}{' (negative)' if c.negative else ''}"
                         for c in d.acceptance_criteria)
    tasks = f"\n  requirements: {', '.join(d.requirement_ids)}; points: {d.points}; priority: {d.priority}"
    return f"[{item.key}] {d.title}\n  {d.sentence}{tasks}\n{criteria}"


def ready_problems(item: Item, known: set[str] | None = None) -> list[str]:
    """Definition of Ready, for what code can decide. `known`: the figures given by the client."""
    d, problems = item.data, []
    if not (d.persona and d.goal and d.benefit):
        problems.append("Ready: persona, goal or benefit is missing")
    if len(d.acceptance_criteria) < 2:
        problems.append("Ready: fewer than two acceptance criteria")
    if len(d.acceptance_criteria) > 8:
        problems.append("Ready: more than eight acceptance criteria, split the story")
    if d.points is None or d.priority is None:
        problems.append("Ready: not estimated or not prioritised")
    if d.points == 13:
        problems.append("Ready: 13 points is too large for a sprint, split the story")
    for c in d.acceptance_criteria:
        word = _VAGUE.search(c.then)
        if word and not re.search(r"\d", c.then):
            problems.append(f"Ready: '{word[0]}' cannot be tested, give a measurable result or an observable behaviour")
    if known is not None:
        invented = [q for c in d.acceptance_criteria for q in invented_quantities(c.then, known)]
        if invented:
            problems.append(f"Ready: {', '.join(dict.fromkeys(invented))} was not given by the client,"
                            " confirm it or remove it")
    return problems


async def known_figures(project_id: str) -> set[str]:
    """Figures written in the specification or in the client's answers."""
    text = [c.content for c in await project_chunks(project_id)]
    text += [q["answer"] or "" for q in await projects.clarifications(project_id)]
    return numbers(" ".join(text))


async def review(stories: list[Item], language: str) -> dict[str, Quality]:
    """Quality of each story, by key."""
    keys = {s.key for s in stories}
    guide = await retrieve_guidelines("INVEST small independent testable", "Definition of Ready")

    def check(o: ReviewOut) -> list[str]:
        missing = keys - {s.key for s in o.stories}
        return [f"story {k} was not reviewed" for k in sorted(missing)]

    out = await structured("critic", ReviewOut, prompt("invest", language),
                           f"Guidelines:\n{guide.text}\n\nStories:\n{fence(chr(10).join(map(story_text, stories)))}",
                           check=check)
    result: dict[str, Quality] = {}
    known = await known_figures(str(get_context().project_id))
    by_key = {s.key: s for s in out.stories}
    for story in stories:
        verdict = by_key[story.key]
        invest = {name: getattr(verdict, name) for name in INVEST}
        failed = [name for name in INVEST if not invest[name]]
        problems = ready_problems(story, known)
        if failed:
            problems.append(f"INVEST ({', '.join(failed)}): {verdict.problem or 'not met'}")
        result[story.key] = Quality(invest=invest, problems=problems)
    return result


async def rewrite(stories: list[Item], analysis: Analysis, language: str) -> dict[str, list[Item]]:
    """Corrected versions of failing stories (each with its sub-tasks), by key."""
    guide = await retrieve_guidelines("splitting stories", "acceptance criteria Given When Then", "small story", per_query=1)
    needed = {s.key: set(s.data.requirement_ids) for s in stories}

    def check(o: RewriteOut) -> list[str]:
        errors = [f"story {k} is missing" for k in sorted(needed.keys() - {s.key for s in o.stories})]
        for s in o.stories:
            errors += check_stories([s], needed[s.key], needed[s.key]) if s.key in needed else [f"unknown story {s.key}"]
        return errors

    text = "\n".join(f"{story_text(s)}\n  To fix: {'; '.join(s.data.quality.problems if s.data.quality else [])}"
                     for s in stories)
    out = await structured("backlog", RewriteOut, prompt("rewrite", language),
                           f"Guidelines:\n{guide.text}\n\nCorrect each story and keep its key. If a story is too large,"
                           f" reduce it to its main goal without losing a requirement.\n\n{fence(text)}", check=check)
    parents = {s.key: s.parent_key for s in stories}
    return {s.key: to_items(s, s.key, parents[s.key], analysis, guide, language) for s in out.stories}
