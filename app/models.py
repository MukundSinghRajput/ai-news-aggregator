"""Shared Pydantic domain models with strict runtime validation."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

SourceName = Literal["openai", "claude", "grok", "youtube"]
ItemStatus = Literal["new", "ready", "published", "failed", "skipped"]


class SourceItem(BaseModel):
    """Normalized news item produced by scrapers."""

    model_config = ConfigDict(strict=True, extra="forbid")

    source: SourceName
    external_id: str = Field(min_length=1, max_length=512)
    url: str = Field(min_length=1)
    title: str = Field(min_length=1)
    summary: str | None = None
    content: str | None = None
    published_at: datetime | None = None
    image_url: str | None = None
    extra: dict[str, Any] = Field(default_factory=dict)


class NewsItemDTO(BaseModel):
    """News item as returned from the database layer."""

    model_config = ConfigDict(strict=True, extra="forbid", from_attributes=True)

    id: str
    source: SourceName
    external_id: str
    url: str
    title: str
    summary: str | None = None
    content: str | None = None
    published_at: datetime | None = None
    image_url: str | None = None
    extra: dict[str, Any] = Field(default_factory=dict)
    status: ItemStatus
    telegram_message_id: int | None = None
    error: str | None = None


class InputRichMessage(BaseModel):
    """Telegram InputRichMessage — exactly one of html or markdown."""

    model_config = ConfigDict(strict=True, extra="forbid")

    html: str | None = None
    markdown: str | None = None
    is_rtl: bool | None = None
    skip_entity_detection: bool | None = None

    @model_validator(mode="after")
    def exactly_one_body(self) -> InputRichMessage:
        has_html = self.html is not None and self.html != ""
        has_md = self.markdown is not None and self.markdown != ""
        if has_html == has_md:
            raise ValueError("Exactly one of html or markdown must be set")
        return self


class InlineKeyboardButton(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    text: str = Field(min_length=1)
    url: str | None = None


class InlineKeyboardMarkup(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    inline_keyboard: list[list[InlineKeyboardButton]]


class SendRichMessageRequest(BaseModel):
    """Payload for Telegram sendRichMessage."""

    model_config = ConfigDict(strict=True, extra="forbid")

    chat_id: str | int
    rich_message: InputRichMessage
    disable_notification: bool = False
    reply_markup: InlineKeyboardMarkup | None = None


class PipelineResult(BaseModel):
    """Summary of one scrape → publish cycle."""

    model_config = ConfigDict(strict=True, extra="forbid")

    scraped: int = 0
    new_items: int = 0
    upserted: int = 0
    skipped: int = 0
    published: int = 0
    failed: int = 0
    nothing_new: bool = False
    errors: list[str] = Field(default_factory=list)
