"""Langfuse tracing. When it is disabled or unreachable the app keeps working."""
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from langfuse import Langfuse, propagate_attributes
from langfuse.langchain import CallbackHandler

from app.config import get_settings
from app.context import get_context
from app.logs import log, redact

_client: Langfuse | None = None


def _mask(data: Any = None, **_: Any) -> Any:
    if isinstance(data, str):
        return redact(data)
    if isinstance(data, dict):
        return {k: _mask(v) for k, v in data.items()}
    if isinstance(data, list):
        return [_mask(v) for v in data]
    return data


def setup_tracing() -> None:
    global _client
    s = get_settings()
    if s.langfuse_enabled and s.langfuse_public_key and s.langfuse_secret_key:
        _client = Langfuse(public_key=s.langfuse_public_key, secret_key=s.langfuse_secret_key,
                           base_url=s.langfuse_base_url, mask=_mask)
    log("tracing", enabled=_client is not None)


def client() -> Langfuse | None:
    return _client


def new_trace_id() -> str:
    return Langfuse.create_trace_id()


def callbacks() -> list[Any]:
    return [CallbackHandler()] if _client else []


@contextmanager
def traced_run(name: str) -> Iterator[None]:
    """Root span of one run, grouped in Langfuse by user and login session (OBS-1)."""
    ctx = get_context()
    if not _client or not ctx.trace_id:
        yield
        return
    with (
        propagate_attributes(user_id=ctx.user_id, session_id=ctx.session_id, trace_name=name,
                             metadata={"thread_id": ctx.thread_id or "", "project_id": ctx.project_id or ""}),
        _client.start_as_current_observation(name=name, trace_context={"trace_id": ctx.trace_id}),
    ):
        yield


@contextmanager
def span(name: str, kind: Any, data: Any) -> Iterator[Any]:
    """A retrieval or tool span. Yields an object with update(), or None when tracing is off."""
    if not _client:
        yield None
        return
    with _client.start_as_current_observation(name=name, as_type=kind, input=data) as obs:
        yield obs


def score(trace_id: str, name: str, value: float, comment: str | None) -> None:
    if _client:
        _client.create_score(trace_id=trace_id, name=name, value=value, comment=comment)


def shutdown() -> None:
    if _client:
        _client.shutdown()
