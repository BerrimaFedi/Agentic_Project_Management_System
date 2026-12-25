"""Application entry point."""
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.staticfiles import StaticFiles
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.store.postgres.aio import AsyncPostgresStore

from app import auth, db, memory, runs, tracing
from app.agents.workflow import build_graph
from app.api import accounts, insights, projects, threads
from app.config import get_settings
from app.logs import log, setup_logging
from app.rag.index import load_knowledge_base

WEB = Path(__file__).parent / "web"


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    s = get_settings()
    setup_logging()
    tracing.setup_tracing()
    pool = await db.open_pool(s.database_url)
    redis = auth.open_redis(s.redis_url)
    await runs.clear_locks()
    checkpointer = AsyncPostgresSaver(pool)
    await checkpointer.setup()
    store = AsyncPostgresStore(pool)
    await store.setup()
    memory.set_store(store)
    runs.set_graph(build_graph(checkpointer))
    await load_knowledge_base()
    log("ready", provider=s.llm_provider, prompt_version=s.prompt_version)
    yield
    tracing.shutdown()
    await redis.aclose()
    await pool.close()


app = FastAPI(title="Agentic Project Management System", lifespan=lifespan)


@app.middleware("http")
async def security_headers(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    if not request.url.path.startswith(("/docs", "/openapi")):
        response.headers["Content-Security-Policy"] = "default-src 'self'"
    return response


@app.get("/health")
async def health() -> dict[str, str]:
    await db.fetch_one("SELECT 1 AS ok")
    await auth.redis().ping()
    s = get_settings()
    return {"status": "ok", "provider": s.llm_provider, "prompt_version": s.prompt_version}


for module in (accounts, projects, threads, insights):
    app.include_router(module.router)
app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
