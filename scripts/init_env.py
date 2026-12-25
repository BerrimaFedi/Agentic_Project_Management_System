"""Create or complete .env from .env.example. Values already set are never changed."""
import re
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GENERATED = {
    "POSTGRES_PASSWORD", "REDIS_PASSWORD", "CLICKHOUSE_PASSWORD", "MINIO_PASSWORD", "LANGFUSE_NEXTAUTH_SECRET",
    "LANGFUSE_SALT", "LANGFUSE_ENCRYPTION_KEY", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY",
    "LANGFUSE_ADMIN_PASSWORD", "GRAFANA_PASSWORD", "GRAFANA_DB_PASSWORD",
}
PREFIX = {"LANGFUSE_PUBLIC_KEY": "pk-lf-", "LANGFUSE_SECRET_KEY": "sk-lf-"}


def main() -> None:
    target = ROOT / ".env"
    text = target.read_text("utf-8") if target.exists() else ""
    current = dict(re.findall(r"^([A-Z_]+)=(.*)$", text, re.MULTILINE))
    lines = []
    for line in (ROOT / ".env.example").read_text("utf-8").splitlines():
        match = re.match(r"^([A-Z_]+)=(.*)$", line)
        if match:
            name, default = match.groups()
            value = current.pop(name, "").strip() or default
            if not value and name in GENERATED:
                value = PREFIX.get(name, "") + secrets.token_hex(32 if name == "LANGFUSE_ENCRYPTION_KEY" else 16)
            line = f"{name}={value}"
        lines.append(line)
    lines += [f"{name}={value}" for name, value in current.items() if value]  # keep the user's own additions
    target.write_text("\n".join(lines) + "\n", "utf-8", newline="\n")
    print(f"{target} is ready.")


if __name__ == "__main__":
    main()
