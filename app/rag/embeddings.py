"""Local multilingual embeddings (French and English), run on the CPU with ONNX."""
import asyncio
import hashlib
import math
import re
from functools import lru_cache

from app.config import get_settings

SIZE = 384


@lru_cache
def _model():  # type: ignore[no-untyped-def]
    from fastembed import TextEmbedding

    return TextEmbedding(get_settings().embedding_model)


def _hash_embedding(text: str) -> list[float]:
    """Bag of hashed words. Deterministic and instant: for tests only."""
    vector = [0.0] * SIZE
    for word in re.findall(r"\w+", text.lower()):
        vector[int(hashlib.md5(word.encode()).hexdigest(), 16) % SIZE] += 1.0
    norm = math.sqrt(sum(v * v for v in vector)) or 1.0
    return [v / norm for v in vector]


def _embed(texts: list[str]) -> list[list[float]]:
    if get_settings().embeddings == "hash":
        return [_hash_embedding(t) for t in texts]
    vectors = [v.tolist() for v in _model().embed(texts)]
    norms = [math.sqrt(sum(x * x for x in v)) or 1.0 for v in vectors]
    return [[x / n for x in v] for v, n in zip(vectors, norms, strict=True)]


async def embed(texts: list[str]) -> list[list[float]]:
    return await asyncio.to_thread(_embed, texts)


@lru_cache
def _reranker():  # type: ignore[no-untyped-def]
    from fastembed.rerank.cross_encoder import TextCrossEncoder

    return TextCrossEncoder(get_settings().rerank_model)


@lru_cache(maxsize=512)
def _relevance(query: str, texts: tuple[str, ...]) -> list[float]:
    """Cached: the agents ask the same guideline questions for every epic, and one search takes about 2 s."""
    return [float(x) for x in _reranker().rerank(query, list(texts))]


async def rerank(query: str, texts: list[str]) -> list[float] | None:
    """Relevance of each text for the query, or None when re-ranking is off."""
    s = get_settings()
    if s.embeddings == "hash" or not s.rerank_model:
        return None
    return await asyncio.to_thread(_relevance, query, tuple(texts))
