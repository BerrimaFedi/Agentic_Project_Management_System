"""Versioned prompts. PROMPT_VERSION selects the folder; a file missing there falls back to v1."""
from pathlib import Path

from app.config import get_settings
from app.security import RULE

_DIR = Path(__file__).parent


def prompt(name: str, language: str = "English") -> str:
    path = _DIR / get_settings().prompt_version / f"{name}.md"
    if not path.exists():
        path = _DIR / "v1" / f"{name}.md"
    return path.read_text("utf-8").replace("{rule}", RULE).replace("{language}", language)
