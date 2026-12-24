"""Stand-in for the GitHub MCP server: same tool name and arguments, writes to a JSON file."""
import json
import os
from pathlib import Path

from mcp.server.fastmcp import FastMCP

server = FastMCP("fake-github")
FILE = Path(os.environ.get("FAKE_GITHUB_FILE", "/tmp/fake_github.json"))


@server.tool()
def issue_write(method: str, owner: str, repo: str, title: str = "", body: str = "", labels: list[str] | None = None,
                issue_number: int | None = None, parent_issue_number: int | None = None) -> str:
    issues = json.loads(FILE.read_text()) if FILE.exists() else []
    if "FAIL" in title:
        raise ValueError("422 Validation Failed")
    entry = {"title": title, "body": body, "labels": labels or [], "parent": parent_issue_number}
    if method == "create":
        issues.append(entry)
        issue_number = len(issues)
    else:
        issues[int(issue_number or 0) - 1].update(entry)
    FILE.write_text(json.dumps(issues))
    return json.dumps({"id": "1", "url": f"https://github.com/{owner}/{repo}/issues/{issue_number}"})


if __name__ == "__main__":
    server.run()
