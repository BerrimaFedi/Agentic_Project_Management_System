"""Settings, read from environment variables (.env)."""
from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

Role = Literal["orchestrator", "analyst", "critic", "backlog"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_ignore_empty=True, extra="ignore")

    database_url: str = "postgresql://apm:apm@postgres:5432/apm"
    redis_url: str = "redis://redis:6379/1"
    session_hours: int = 12
    cookie_secure: bool = False
    max_upload_mb: int = 10

    llm_provider: Literal["groq", "ollama", "openai", "anthropic"] = "groq"
    groq_api_key: str = ""
    openai_api_key: str = ""
    anthropic_api_key: str = ""
    ollama_base_url: str = "http://ollama:11434"
    model_orchestrator: str = "openai/gpt-oss-20b"  # chosen by measurement: eval/results/tool-choice.json
    model_analyst: str = "openai/gpt-oss-120b"
    model_critic: str = "openai/gpt-oss-20b"
    model_backlog: str = "openai/gpt-oss-120b"
    model_fallbacks: str = ""  # comma separated, used when a daily quota is exhausted
    llm_tokens_per_minute: int = 8000  # 0 = no pacing
    llm_max_output_tokens: int = 3500
    llm_timeout_seconds: int = 120
    structured_max_attempts: int = 3

    embeddings: Literal["fastembed", "hash"] = "fastembed"  # "hash" is for tests only
    embedding_model: str = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    # Multilingual. Chosen by measurement: eval/results/retrieval-*.json. Empty = no re-ranking.
    rerank_model: str = "BAAI/bge-reranker-v2-m3-int8"
    kb_dir: str = "kb"

    critic_max_iterations: int = 2
    prompt_version: str = "v1"

    github_repo: str = ""  # owner/name
    github_token: str = ""
    github_mcp_command: str = (
        "github-mcp-server stdio --tools=issue_write,issue_read,list_issues,list_label,label_write")

    langfuse_enabled: bool = True
    langfuse_base_url: str = "http://langfuse-web:3000"
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""

    def model_for(self, role: Role) -> str:
        return str(getattr(self, f"model_{role}"))


@lru_cache
def get_settings() -> Settings:
    return Settings()
