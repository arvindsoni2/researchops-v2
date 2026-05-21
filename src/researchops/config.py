from __future__ import annotations

import logging
from functools import lru_cache

import httpx
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
    )

    # LLM
    anthropic_api_key: SecretStr = Field(..., description="Anthropic API key for synthesis")
    anthropic_model: str = "claude-haiku-4-5-20251001"
    ollama_host: str = "http://localhost:11434"
    ollama_model: str = "qwen3.5:4b-instruct-q4_K_M"

    # Email
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 465
    gmail_address: str = Field(..., description="Gmail address for send and receive")
    gmail_app_password: SecretStr = Field(..., description="Gmail app password (16 chars)")

    # Optional source keys
    github_token: SecretStr | None = None
    reddit_client_id: str | None = None
    reddit_client_secret: SecretStr | None = None

    # Cost guards
    max_search_queries_per_run: int = 8
    max_haiku_tokens_per_run: int = 50000
    daily_cost_ceiling_pence: int = 50

    # Behaviour
    timezone: str = "Europe/London"
    log_level: str = "INFO"

    def check_ollama_reachable(self) -> None:
        """Warn (never crash) if Ollama is not responding — it may just be off."""
        try:
            resp = httpx.get(f"{self.ollama_host}/api/tags", timeout=3.0)
            resp.raise_for_status()
        except Exception as exc:
            logger.warning("Ollama not reachable at %s: %s", self.ollama_host, exc)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
