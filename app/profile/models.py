"""User interest profile models (Pydantic-strict)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.models import SourceName


class Interest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    keywords: list[str] = Field(default_factory=list)
    sources: list[SourceName] | None = None
    min_relevance: float = Field(default=0.0, ge=0.0, le=1.0)
    include_youtube: bool = True
    max_posts_per_run: int = Field(default=20, ge=1, le=100)


class Profile(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    name: str = "default"
    interests: Interest = Field(default_factory=Interest)
    telegram_chat_id: str | None = None
