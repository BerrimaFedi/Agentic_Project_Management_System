import json
import os
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any

SERVER = os.environ.get("TEST_DATABASE_SERVER", "postgresql://apm:apm@localhost:5432")
DATABASE = f"test_{uuid.uuid4().hex[:8]}"
os.environ.update(DATABASE_URL=f"{SERVER}/{DATABASE}", EMBEDDINGS="hash", LANGFUSE_ENABLED="false",
                  LLM_TOKENS_PER_MINUTE="0", GITHUB_REPO="demo/sandbox", GITHUB_TOKEN="test-token",
                  GITHUB_MCP_COMMAND="python tests/fake_github_mcp.py")

import psycopg  # noqa: E402
import pytest  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402

from app import llm  # noqa: E402
from app.main import app, lifespan  # noqa: E402
from tests.fake_model import FakeModel  # noqa: E402

SPEC = """# Room booking
## 1 Context
The association manages 4 rooms for its members.
## 2 Bookings
### 2.1 Create a booking
Members must book a room quickly for a given date.
### 2.2 Cancel
Members can cancel a booking up to 24 hours before.
## 3 Rates
| Room | Price |
|---|---|
| Blue | 20 EUR |
| Red | 35 EUR |
"""


@pytest.fixture(scope="session", autouse=True)
async def started_app() -> AsyncIterator[None]:
    with psycopg.connect(f"{SERVER}/apm", autocommit=True) as conn:
        conn.execute(f"CREATE DATABASE {DATABASE}")
    async with AsyncExitStack() as stack:
        await stack.enter_async_context(lifespan(app))
        yield
    with psycopg.connect(f"{SERVER}/apm", autocommit=True) as conn:
        conn.execute(f"DROP DATABASE {DATABASE} WITH (FORCE)")


@pytest.fixture
def model(monkeypatch: pytest.MonkeyPatch) -> FakeModel:
    fake = FakeModel(script={}, calls=[])
    monkeypatch.setattr(llm, "model_factory", lambda name: fake)
    from app.agents import orchestrator

    monkeypatch.setattr(orchestrator, "model_factory", lambda name: fake)
    return fake


@pytest.fixture
def github(tmp_path: Path) -> Iterator[Callable[[], list[dict[str, Any]]]]:
    """Issues received by the fake GitHub server."""
    path = Path("/tmp/fake_github.json")
    path.unlink(missing_ok=True)
    yield lambda: json.loads(path.read_text()) if path.exists() else []
    path.unlink(missing_ok=True)


class Client:
    """A logged-in user with a project and a conversation."""

    def __init__(self, http: AsyncClient, username: str) -> None:
        self.http, self.username = http, username
        self.project = self.thread = ""

    async def stream(self, path: str, body: dict[str, Any]) -> list[dict[str, Any]]:
        response = await self.http.post(f"/api/threads/{self.thread}{path}", json=body)
        assert response.status_code == 200, response.text
        return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]

    async def say(self, text: str) -> list[dict[str, Any]]:
        return await self.stream("/messages", {"text": text})

    async def act(self, action: str) -> list[dict[str, Any]]:
        return await self.stream("/actions", {"action": action})

    async def upload(self, name: str = "spec.md", data: bytes = SPEC.encode()) -> Any:
        return await self.http.post(f"/api/projects/{self.project}/documents", files={"file": (name, data)})

    async def get(self, path: str) -> Any:
        response = await self.http.get(f"/api{path}")
        assert response.status_code == 200, response.text
        return response.json()

    async def backlog(self) -> list[dict[str, Any]]:
        return await self.get(f"/projects/{self.project}/backlog")

    async def ready_backlog(self) -> list[dict[str, Any]]:
        await self.upload()
        await self.act("analyse")
        await self.say("skip")
        await self.act("generate")
        return await self.backlog()


@pytest.fixture
async def new_client() -> AsyncIterator[Callable[[], Awaitable[Client]]]:
    async with AsyncExitStack() as stack:
        async def make() -> Client:
            http = await stack.enter_async_context(AsyncClient(transport=ASGITransport(app), base_url="http://test"))
            client = Client(http, f"user{uuid.uuid4().hex[:10]}")
            response = await http.post("/api/register", json={"username": client.username, "password": "password123"})
            assert response.status_code == 201, response.text
            client.project = (await http.post("/api/projects", json={"name": "Demo"})).json()["id"]
            client.thread = (await http.post("/api/threads", json={"project_id": client.project})).json()["id"]
            return client

        yield make


@pytest.fixture
async def client(new_client: Callable[[], Awaitable[Client]], model: FakeModel) -> Client:
    return await new_client()


def texts(events: list[dict[str, Any]], kind: str = "message") -> str:
    return "\n".join(e["text"] for e in events if e["type"] == kind)
