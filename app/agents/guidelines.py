"""Retrieve Scrum guidelines for an agent and turn its references back into names (RAG-2)."""
from app.context import get_context
from app.rag.index import Hit, search_guidelines


def _name(hit: Hit) -> str:
    return f"{hit.section} ({hit.filename})"


class Guidelines:
    def __init__(self, hits: list[Hit]) -> None:
        self.names = {f"G{i}": _name(h) for i, h in enumerate(hits, 1)}
        self.text = "\n".join(f"[G{i}] {h.section}: {h.content}" for i, h in enumerate(hits, 1))

    def resolve(self, refs: list[str]) -> list[str]:
        """Keep only references to guidelines that were really retrieved."""
        return list(dict.fromkeys(self.names[r.strip("[] ")] for r in refs if r.strip("[] ") in self.names))


async def retrieve_guidelines(*queries: str, per_query: int = 2) -> Guidelines:
    hits: dict[int, Hit] = {}
    for query in queries:
        for hit in await search_guidelines(query, get_context().project_id, per_query):
            hits.setdefault(hit.id, hit)
    return Guidelines(list(hits.values()))
