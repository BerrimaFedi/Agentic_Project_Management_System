"""Stand-in for the GitHub MCP server: same tool names and arguments, writes to a JSON file."""
import json
import os
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

server = FastMCP("fake-github")
FILE = Path(os.environ.get("FAKE_GITHUB_FILE", "/tmp/fake_github.json"))


def load() -> list[dict[str, Any]]:
    return json.loads(FILE.read_text()) if FILE.exists() else []


@server.tool()
def issue_write(method: str, owner: str, repo: str, title: str | None = None, body: str | None = None,
                labels: list[str] | None = None, issue_number: int | None = None, state: str | None = None,
                state_reason: str | None = None, parent_issue_number: int | None = None, type: str | None = None) -> str:
    issues = load()
    if "FAIL" in (title or ""):
        raise ValueError("422 Validation Failed")
    entry = {"title": title, "body": body, "labels": labels, "parent": parent_issue_number, "state": state, "type": type}
    if method == "create":
        issues.append({**entry, "state": "open"})
        issue_number = len(issues)
    else:
        issues[int(issue_number or 0) - 1].update({k: v for k, v in entry.items() if v is not None})
    FILE.write_text(json.dumps(issues))
    return json.dumps({"id": "1", "url": f"https://github.com/{owner}/{repo}/issues/{issue_number}"})


@server.tool()
def issue_read(method: str, owner: str, repo: str, issue_number: int) -> str:
    return json.dumps({"labels": [{"name": n} for n in load()[issue_number - 1]["labels"]]})


@server.tool()
def list_issues(owner: str, repo: str, perPage: int = 30, after: str | None = None,  # noqa: N803
                fields: list[str] | None = None) -> str:
    start = int(after or 0)
    page = [{"number": i, "body": x["body"]} for i, x in enumerate(load(), 1)][start:start + 5]
    more = start + 5 < len(load())
    return json.dumps({"issues": page, "pageInfo": {"hasNextPage": more, "endCursor": str(start + 5)}})


if __name__ == "__main__":
    server.run()
