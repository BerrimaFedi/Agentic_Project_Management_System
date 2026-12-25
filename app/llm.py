"""Every model call goes through here: pacing, retries, validation and usage records."""
import asyncio
import json
import math
import time
from collections import defaultdict, deque
from collections.abc import Awaitable, Callable
from functools import partial
from typing import Any, TypeVar

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from pydantic import BaseModel, SecretStr

from app import db
from app.config import Role, get_settings
from app.context import get_context
from app.logs import log, redact

T = TypeVar("T", bound=BaseModel)
Check = Callable[[Any], list[str]]


class QuotaExhausted(Exception):
    """The provider's daily quota is used up for every configured model."""


class InvalidOutput(Exception):
    """The model did not return a valid structured output within the allowed attempts."""


def build_model(model: str) -> BaseChatModel:
    """Create the chat model for the provider chosen in .env."""
    s = get_settings()
    limit, timeout = s.llm_max_output_tokens, s.llm_timeout_seconds
    if s.llm_provider == "groq":
        from langchain_groq import ChatGroq

        effort = "low" if "gpt-oss" in model else None
        thoughts: Any = "hidden" if "qwen" in model else None  # otherwise they are mixed with the answer
        return ChatGroq(model=model, api_key=SecretStr(s.groq_api_key), temperature=0.2, max_retries=0,
                        max_tokens=limit, timeout=timeout, reasoning_effort=effort, reasoning_format=thoughts)
    if s.llm_provider == "ollama":
        from langchain_ollama import ChatOllama

        return ChatOllama(model=model, base_url=s.ollama_base_url, temperature=0.2, num_predict=limit,
                          num_ctx=8192, reasoning=False)
    if s.llm_provider == "openai":
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(model=model, api_key=SecretStr(s.openai_api_key), max_retries=2,
                          max_completion_tokens=limit, timeout=timeout)
    from langchain_anthropic import ChatAnthropic

    return ChatAnthropic(model_name=model, api_key=SecretStr(s.anthropic_api_key), max_retries=2,
                         max_tokens_to_sample=limit, timeout=timeout, stop=None)


# Tests replace this factory with a scripted model.
model_factory: Callable[[str], BaseChatModel] = build_model


class Pacer:
    """Keeps each model under its tokens-per-minute limit by waiting before a call."""

    def __init__(self) -> None:
        self._used: dict[str, deque[list[float]]] = defaultdict(deque)  # [time, tokens]
        self._locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    async def reserve(self, model: str, tokens: int, limit: int) -> list[float]:
        """Wait until the call fits. The reservation is corrected later to the tokens really used."""
        if limit <= 0:
            return [0, 0]
        tokens = min(tokens, limit)
        async with self._locks[model]:
            used = self._used[model]
            while True:
                now = time.monotonic()
                while used and used[0][0] <= now - 60:
                    used.popleft()
                if sum(t for _, t in used) + tokens <= limit:
                    used.append([now, tokens])
                    return used[-1]
                await asyncio.sleep(max(0.1, used[0][0] + 60 - now))


_pacer = Pacer()


def estimate_tokens(text: str) -> int:
    return math.ceil(len(text) / 3.5)


def models_for(role: Role) -> list[str]:
    """The role's model, then the fallbacks used when a daily quota runs out."""
    s = get_settings()
    extra = [m.strip() for m in s.model_fallbacks.split(",") if m.strip()]
    return list(dict.fromkeys([s.model_for(role), *extra]))


def total_tokens(message: BaseMessage | None) -> int:
    usage = message.usage_metadata if isinstance(message, AIMessage) else None
    return usage["total_tokens"] if usage else 0


async def guarded(model: str, tokens: int, call: Callable[[], Awaitable[Any]],
                  answer: Callable[[Any], BaseMessage | None]) -> tuple[Any, int]:
    """Run one model call and return its result and duration in ms (without the waiting time).

    Short rate limits are waited out, long ones raise QuotaExhausted.
    """
    limit = get_settings().llm_tokens_per_minute
    for attempt in range(4):
        reservation = await _pacer.reserve(model, tokens, limit)
        started = time.monotonic()
        try:
            result = await call()
            latency = round((time.monotonic() - started) * 1000)
            reservation[1] = total_tokens(answer(result)) or reservation[1]
            return result, latency
        except Exception as exc:
            if getattr(exc, "status_code", None) != 429:
                raise
            headers = getattr(getattr(exc, "response", None), "headers", {})
            delay = float(headers.get("retry-after") or 15)
            log("rate_limited", model=model, retry_after=delay, attempt=attempt)
            if delay > 90 or attempt == 3:
                raise QuotaExhausted(f"{model}: quota used up, retry in {round(delay / 60)} min") from exc
            await asyncio.sleep(delay + 0.5)
    raise AssertionError("unreachable")


async def record_call(agent: str, model: str, latency: int, message: BaseMessage | None, *,
                      schema: str | None = None, attempt: int = 1, error: str | None = None) -> None:
    usage: Any = (message.usage_metadata if isinstance(message, AIMessage) else None) or {}
    ctx = get_context()
    tokens_in, tokens_out = usage.get("input_tokens", 0), usage.get("output_tokens", 0)
    await db.execute(
        "INSERT INTO llm_calls (user_id, session_id, thread_id, project_id, trace_id, agent, model,"
        " output_schema, attempt, valid, error, input_tokens, output_tokens, latency_ms)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        ctx.user_id, ctx.session_id, ctx.thread_id, ctx.project_id, ctx.trace_id, agent, model,
        schema, attempt, error is None, redact(error)[:1000] if error else None, tokens_in, tokens_out, latency,
    )
    log("llm_call", agent=agent, model=model, output_schema=schema, attempt=attempt, valid=error is None,
        input_tokens=tokens_in, output_tokens=tokens_out, latency_ms=latency)


def _reason(error: BaseException) -> str:
    """The useful part of a parser error: its cause, not the copy of the whole answer in front of it."""
    body = getattr(error, "body", None)
    if isinstance(body, dict) and isinstance(body.get("error"), dict):
        return str(body["error"].get("message"))[:1200]
    return str(error.__cause__ or error)[-1200:]


async def structured(role: Role, schema: type[T], system: str, user: str, check: Check | None = None) -> T:
    """Ask for an output matching `schema`. Invalid answers are sent back with the errors (BKL-4)."""
    s = get_settings()
    messages: list[BaseMessage] = [SystemMessage(system), HumanMessage(user)]
    size = estimate_tokens(system + user + json.dumps(schema.model_json_schema()))
    # Groq can force the decoder to follow the schema; the other providers do it by default.
    strict = {"strict": True} if s.llm_provider == "groq" else {}
    names, errors = models_for(role), ["no attempt made"]
    attempt = 0
    while attempt < s.structured_max_attempts:
        name = names[0]
        runnable = model_factory(name).with_structured_output(
            schema, method="json_schema", include_raw=True, **strict)
        latency = 0
        config: Any = {"run_name": f"{role}:{schema.__name__}", "tags": ["structured"]}
        try:
            result, latency = await guarded(
                name, size + s.llm_max_output_tokens, partial(runnable.ainvoke, messages, config), lambda r: r["raw"])
        except QuotaExhausted:
            if len(names) == 1:
                raise
            names.pop(0)
            continue
        except Exception as exc:
            # Some providers reject an answer that breaks the schema with an HTTP 400.
            if getattr(exc, "status_code", None) != 400:
                raise
            result = {"raw": None, "parsed": None, "parsing_error": exc}
        attempt += 1
        parsed, raw = result["parsed"], result["raw"]
        errors = [_reason(result["parsing_error"])] if result["parsing_error"] else []
        if parsed is None and not errors:
            errors = ["The answer was empty."]
        if not errors and check:
            errors = check(parsed)
        await record_call(role, name, latency, raw, schema=schema.__name__, attempt=attempt,
                          error="; ".join(errors) or None)
        if not errors:
            return parsed  # type: ignore[no-any-return]
        # Send only the last invalid answer back, to stay within the token limit.
        previous = parsed.model_dump_json() if parsed is not None else ""
        messages = [SystemMessage(system), HumanMessage(user)]
        if previous and len(previous) < 6000:
            messages.append(AIMessage(previous))
        messages.append(HumanMessage("Your answer was invalid. Correct these errors and return the complete"
                                     " answer again:\n- " + "\n- ".join(errors[:12])))
    raise InvalidOutput(f"{schema.__name__}: still invalid after {attempt} attempts: {'; '.join(errors)[:500]}")
