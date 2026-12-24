"""Identifiers of the current run. Logs, traces and stored interactions all read them here."""
from contextvars import ContextVar
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class RunContext:
    user_id: str | None = None
    session_id: str | None = None
    thread_id: str | None = None
    project_id: str | None = None
    trace_id: str | None = None

    def ids(self) -> dict[str, str | None]:
        return asdict(self)


_current: ContextVar[RunContext] = ContextVar("run_context", default=RunContext())


def get_context() -> RunContext:
    return _current.get()


def set_context(ctx: RunContext) -> None:
    _current.set(ctx)
