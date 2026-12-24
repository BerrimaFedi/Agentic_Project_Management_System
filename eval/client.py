"""Small API client used by the live check and by the evaluation."""
import json
import sys
import time
import uuid
from typing import Any

import httpx

Event = dict[str, Any]


class Api:
    def __init__(self, base_url: str, username: str = "", password: str = "") -> None:
        self.http = httpx.Client(base_url=base_url, timeout=httpx.Timeout(30, read=900))
        self.username = username or f"eval{uuid.uuid4().hex[:8]}"
        self.password = password or uuid.uuid4().hex
        account = {"username": self.username, "password": self.password}
        self.http.post("/api/login" if username else "/api/register", json=account).raise_for_status()
        self.project = self.thread = ""

    def new_project(self, name: str) -> None:
        self.project = self.post("/projects", {"name": name})["id"]
        self.thread = self.post("/threads", {"project_id": self.project})["id"]

    def get(self, path: str) -> Any:
        response = self.http.get(f"/api{path}")
        response.raise_for_status()
        return response.json()

    def post(self, path: str, body: Event) -> Any:
        response = self.http.post(f"/api{path}", json=body)
        response.raise_for_status()
        return response.json()

    def upload(self, name: str, data: bytes) -> Any:
        response = self.http.post(f"/api/projects/{self.project}/documents", files={"file": (name, data)})
        response.raise_for_status()
        return response.json()

    def stream(self, path: str, body: Event) -> list[Event]:
        events: list[Event] = []
        started = time.monotonic()
        with self.http.stream("POST", f"/api/threads/{self.thread}{path}", json=body) as response:
            if response.is_error:
                response.read()
                response.raise_for_status()
            for line in response.iter_lines():
                if line.startswith("data: "):
                    event = json.loads(line[6:])
                    events.append(event)
                    if event["type"] in ("progress", "message", "error"):
                        print(f"[{time.monotonic() - started:5.0f}s] {event['type']}: {event['text']}", file=sys.stderr)
        return events
