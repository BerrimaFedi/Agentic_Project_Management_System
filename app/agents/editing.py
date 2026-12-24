"""Split, merge and rewrite stories on the user's request (BKL-7)."""
import re
from typing import Literal

from psycopg.types.json import Jsonb

from app import db, projects
from app.agents.backlog import check_stories, to_items
from app.agents.guidelines import retrieve_guidelines
from app.agents.quality import client_words, ready_problems, story_text
from app.agents.schemas import Item, ItemData, Quality, StoriesOut
from app.context import get_context
from app.interactions import record
from app.llm import structured
from app.prompts import prompt
from app.security import fence

Change = Literal["split", "merge", "rewrite"]


class EditError(ValueError):
    """The request cannot be applied. The message is shown to the user."""


def normalise_key(key: str) -> str:
    """'story 4', 's4' and '4' all mean S4."""
    number = re.search(r"\d+", key)
    if not number:
        raise EditError(f"'{key}' is not a story key.")
    return f"S{number[0]}"


async def change_stories(change: Change, keys: list[str], instruction: str) -> str:
    project_id = str(get_context().project_id)
    keys = list(dict.fromkeys(normalise_key(k) for k in keys))
    rows = {r["key"]: r for r in await projects.backlog(project_id) if r["type"] == "story"}
    missing = [k for k in keys if k not in rows]
    if missing:
        raise EditError(f"There is no story {', '.join(missing)}.")
    if (change == "merge") != (len(keys) > 1):
        raise EditError("Merging needs at least two stories; splitting and rewriting work on one story.")
    analysis = await projects.latest_analysis(project_id)
    assert analysis
    language = await projects.language(project_id)
    stories = [Item(key=k, parent_key=rows[k]["parent_key"], type="story", data=ItemData.model_validate(rows[k]["data"]))
               for k in keys]
    wanted = {i for s in stories for i in s.data.requirement_ids}
    guide = await retrieve_guidelines("splitting stories" if change == "split" else "merging stories",
                                      "acceptance criteria Given When Then", per_query=1)

    def check(o: StoriesOut) -> list[str]:
        errors = check_stories(o.stories, wanted, wanted)
        if change == "split" and len(o.stories) < 2:
            errors.append("return at least two stories")
        if change != "split" and len(o.stories) != 1:
            errors.append("return exactly one story")
        return errors

    order = {"split": "Split this story into 2 to 4 stories that each have value alone.",
             "merge": "Merge these stories into one, keeping every distinct acceptance criterion.",
             "rewrite": "Rewrite this story."}[change]
    out = await structured("backlog", StoriesOut, prompt("rewrite", language),
                           f"Guidelines:\n{guide.text}\n\n{order}\nUser's wish: {instruction or 'none'}\n\n"
                           f"{fence(chr(10).join(map(story_text, stories)))}", check=check)
    highest = max(int(k[1:]) for k in rows)
    new_keys = [keys[0], *(f"S{highest + i}" for i in range(1, len(out.stories)))]
    results = [to_items(s, k, stories[0].parent_key, analysis, guide, language)
               for s, k in zip(out.stories, new_keys, strict=True)]
    source = await client_words(project_id)
    for items in results:
        items[0].data.quality = Quality(problems=ready_problems(items[0], source))
    await _apply(project_id, rows, keys, results)
    await record("human_edit", action=change, items=keys, instruction=instruction,
                 before=[rows[k]["data"] for k in keys], after=[i.model_dump() for r in results for i in r])
    return f"{change.capitalize()} done: " + "; ".join(f"{r[0].key} {r[0].data.title}" for r in results)


async def _apply(project_id: str, rows: dict[str, db.Row], keys: list[str], results: list[list[Item]]) -> None:
    """The first story keeps its row, so it also keeps its ticket. Changed stories become drafts again."""
    first = rows[keys[0]]
    async with db.pool().connection() as conn, conn.transaction():
        place = await (await conn.execute("SELECT parent_id, position FROM backlog_items WHERE id = %s",
                                          (first["id"],))).fetchone()
        assert place
        for key in keys[1:]:
            if rows[key]["ticket_number"]:
                await conn.execute("INSERT INTO retired_tickets (project_id, ticket_number, title) VALUES (%s, %s, %s)",
                                   (project_id, rows[key]["ticket_number"], rows[key]["data"]["title"]))
            await conn.execute("DELETE FROM backlog_items WHERE id = %s", (rows[key]["id"],))
        await conn.execute("DELETE FROM backlog_items WHERE parent_id = %s", (first["id"],))
        for index, (story, *subtasks) in enumerate(results):
            if index == 0:
                await conn.execute("UPDATE backlog_items SET data = %s, status = 'draft', updated_at = now() WHERE id = %s",
                                   (Jsonb(story.data.model_dump()), first["id"]))
                parent = first["id"]
            else:
                parent = await _insert(conn, project_id, place["parent_id"], place["position"], story)
            for subtask in subtasks:
                await _insert(conn, project_id, parent, place["position"], subtask)


async def _insert(conn: db.Connection, project_id: str, parent_id: object, position: int, item: Item) -> object:
    row = await (await conn.execute(
        "INSERT INTO backlog_items (project_id, parent_id, key, type, position, data) VALUES (%s, %s, %s, %s, %s, %s)"
        " RETURNING id", (project_id, parent_id, item.key, item.type, position, Jsonb(item.data.model_dump())))).fetchone()
    assert row
    return row["id"]
