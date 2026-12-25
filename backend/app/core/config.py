from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[3]
DEV_SECRET = "development-only-secret-do-not-use-in-production"  # noqa: S105


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    environment: Literal["development", "production"] = "development"
    secret_key: str = DEV_SECRET
    public_url: str = "http://localhost:5173"  # where users reach the dashboard
    render_external_url: str = ""  # Render sets this to the backend's own address
    database_url: str = f"sqlite:///{(ROOT / 'gitrisk.db').as_posix()}"

    task_backend: Literal["inline", "celery"] = "inline"
    redis_url: str = "redis://localhost:6379/0"
    max_attempts: int = 4
    inline_workers: int = 2  # analyses at once when TASK_BACKEND=inline
    open_signup: bool | None = None  # unset: anyone in development; in production only until the first company exists
    internal_endpoints: bool = True  # /metrics and /docs; turn off when the API itself is on the internet

    graph_backend: Literal["sql", "neo4j"] = "sql"
    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: str = ""

    github_app_id: str = ""
    github_app_slug: str = ""
    github_private_key: str = ""  # PEM contents; "\n" sequences are accepted
    github_private_key_path: str = ""
    github_webhook_secret: str = ""
    github_client_id: str = ""
    github_client_secret: str = ""
    github_token: str = ""  # optional, for reading public repositories: 5,000 requests an hour instead of 60
    github_api_url: str = "https://api.github.com"

    risk_scorer: Literal["heuristic", "model"] = "heuristic"
    llm_provider: str = ""  # "", "openai" or "gemini"
    llm_api_key: str = ""
    llm_model: str = ""
    embedding_provider: Literal["hashing", "openai"] = "hashing"
    embedding_api_key: str = ""
    embedding_model: str = ""

    @field_validator("database_url")
    @classmethod
    def _use_psycopg(cls, url: str) -> str:
        """Hosts such as Neon hand out postgres:// or postgresql:// addresses; SQLAlchemy needs the driver's name."""
        for prefix in ("postgres://", "postgresql://"):
            if url.startswith(prefix):
                return "postgresql+psycopg://" + url.removeprefix(prefix)
        return url

    @field_validator("public_url")
    @classmethod
    def _no_trailing_slash(cls, url: str) -> str:
        return url.rstrip("/")

    @field_validator("github_token")
    @classmethod
    def _strip_token(cls, token: str) -> str:
        return token.strip()

    @model_validator(mode="after")
    def _production_is_locked_down(self):
        if self.environment == "production":
            if self.secret_key == DEV_SECRET or len(self.secret_key) < 32:
                raise ValueError("SECRET_KEY must be set to at least 32 random characters in production")
            if self.github_app_id and not self.github_webhook_secret:
                raise ValueError("GITHUB_WEBHOOK_SECRET is required when the GitHub App is configured")
        return self

    @property
    def private_key(self) -> str:
        if self.github_private_key_path:
            return Path(self.github_private_key_path).read_text(encoding="utf-8")
        return self.github_private_key.replace("\\n", "\n")

    @property
    def github_configured(self) -> bool:
        return bool(self.github_app_id and (self.github_private_key or self.github_private_key_path))


@lru_cache
def get_settings() -> Settings:
    return Settings()
