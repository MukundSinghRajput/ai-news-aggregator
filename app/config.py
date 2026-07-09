"""Application settings — values come from environment / .env (not hardcoded)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """
    Runtime configuration from environment / .env only.

    Put defaults in `.env` or `.env.example`, not in this file.
    Domain models remain Pydantic-strict elsewhere.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    database_url: str
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    youtube_channel_ids: str = ""
    profile_path: Path = Path("./profile.json")

    # Comma-separated feed URLs (see .env)
    openai_rss_url: str
    claude_rss_urls: str
    grok_rss_url: str
    claude_blog_url: str = "https://claude.com/blog"
    xai_news_url: str = "https://x.ai/news"

    # Scrape every N minutes when running without --once (default via .env: 360 = 6h)
    scrape_interval_minutes: int = Field(default=360, ge=1)

    llm_api_key: str = ""
    llm_base_url: str = ""
    llm_model: str = ""

    http_timeout_seconds: float = Field(default=30.0, gt=0)
    telegram_delay_seconds: float = Field(default=1.0, ge=0)
    max_transcript_chars: int = Field(default=8000, ge=100)
    dry_run: bool = False

    @field_validator(
        "youtube_channel_ids",
        "claude_rss_urls",
        "openai_rss_url",
        "grok_rss_url",
        mode="before",
    )
    @classmethod
    def coerce_str(cls, value: object) -> str:
        if value is None:
            return ""
        return str(value).strip()

    def youtube_channels(self) -> list[str]:
        if not self.youtube_channel_ids.strip():
            return []
        return [c.strip() for c in self.youtube_channel_ids.split(",") if c.strip()]

    def claude_feeds(self) -> list[str]:
        if not self.claude_rss_urls.strip():
            return []
        return [u.strip() for u in self.claude_rss_urls.split(",") if u.strip()]

    def require_telegram(self) -> None:
        if self.dry_run:
            return
        if not self.telegram_bot_token.strip():
            raise ValueError("TELEGRAM_BOT_TOKEN is required (or set DRY_RUN=true)")
        if not self.telegram_chat_id.strip():
            raise ValueError("TELEGRAM_CHAT_ID is required (or set DRY_RUN=true)")


@lru_cache
def get_settings() -> Settings:
    return Settings()
