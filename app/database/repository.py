"""Repository for news items — Pydantic in/out at boundaries."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import NewsItem
from app.models import NewsItemDTO, SourceItem


def _to_dto(row: NewsItem) -> NewsItemDTO:
    return NewsItemDTO(
        id=str(row.id),
        source=row.source,  # type: ignore[arg-type]
        external_id=row.external_id,
        url=row.url,
        title=row.title,
        summary=row.summary,
        content=row.content,
        published_at=row.published_at,
        image_url=row.image_url,
        extra=dict(row.extra or {}),
        status=row.status,  # type: ignore[arg-type]
        telegram_message_id=row.telegram_message_id,
        error=row.error,
    )


def known_external_ids(
    session: Session,
    source: str | None = None,
) -> dict[str, set[str]]:
    """
    Return {source: {external_id, ...}} for items already in the DB.
    Used to skip re-scraping / re-processing known posts.
    """
    stmt = select(NewsItem.source, NewsItem.external_id)
    if source is not None:
        stmt = stmt.where(NewsItem.source == source)
    rows = session.execute(stmt).all()
    out: dict[str, set[str]] = {}
    for src, ext in rows:
        out.setdefault(str(src), set()).add(str(ext))
    return out


def exists(session: Session, source: str, external_id: str) -> bool:
    stmt = (
        select(NewsItem.id)
        .where(NewsItem.source == source, NewsItem.external_id == external_id)
        .limit(1)
    )
    return session.scalar(stmt) is not None


def get_latest_item(session: Session, source: str) -> NewsItemDTO | None:
    """Most recently published (then created) item for a source."""
    stmt = (
        select(NewsItem)
        .where(NewsItem.source == source)
        .order_by(
            NewsItem.published_at.desc().nulls_last(),
            NewsItem.created_at.desc(),
        )
        .limit(1)
    )
    row = session.scalar(stmt)
    return _to_dto(row) if row else None


def filter_new_source_items(
    session: Session,
    items: list[SourceItem],
) -> list[SourceItem]:
    """Keep only items whose (source, external_id) is not already stored."""
    if not items:
        return []
    known = known_external_ids(session)
    fresh: list[SourceItem] = []
    for item in items:
        if item.external_id in known.get(item.source, set()):
            continue
        fresh.append(item)
    return fresh


def upsert_item(session: Session, item: SourceItem) -> tuple[NewsItemDTO, bool]:
    """
    Insert or update a news item.
    Returns (dto, created). Does not re-queue already published items.
    """
    stmt = select(NewsItem).where(
        NewsItem.source == item.source,
        NewsItem.external_id == item.external_id,
    )
    existing = session.scalar(stmt)
    now = datetime.now(timezone.utc)

    if existing is None:
        row = NewsItem(
            source=item.source,
            external_id=item.external_id,
            url=item.url,
            title=item.title,
            summary=item.summary,
            content=item.content,
            published_at=item.published_at,
            image_url=item.image_url,
            extra=item.extra,
            status="new",
            created_at=now,
            updated_at=now,
        )
        session.add(row)
        session.flush()
        return _to_dto(row), True

    # Already known — do not thrash published/skipped status
    existing.url = item.url
    existing.title = item.title
    if item.summary:
        existing.summary = item.summary
    if item.content:
        existing.content = item.content
    if item.published_at:
        existing.published_at = item.published_at
    if item.image_url:
        existing.image_url = item.image_url
    existing.extra = {**(existing.extra or {}), **item.extra}
    existing.updated_at = now
    session.flush()
    return _to_dto(existing), False


def list_by_statuses(
    session: Session,
    statuses: Sequence[str],
    limit: int = 50,
) -> list[NewsItemDTO]:
    """Return pending items, newest first (so latest YouTube/blog wins)."""
    stmt = (
        select(NewsItem)
        .where(NewsItem.status.in_(list(statuses)))
        .order_by(
            NewsItem.published_at.desc().nulls_last(),
            NewsItem.created_at.desc(),
        )
        .limit(limit)
    )
    rows = session.scalars(stmt).all()
    return [_to_dto(r) for r in rows]


def get_by_id(session: Session, item_id: str) -> NewsItemDTO | None:
    row = session.get(NewsItem, UUID(item_id))
    return _to_dto(row) if row else None


def set_status(
    session: Session,
    item_id: str,
    status: str,
    *,
    telegram_message_id: int | None = None,
    error: str | None = None,
    summary: str | None = None,
) -> NewsItemDTO | None:
    row = session.get(NewsItem, UUID(item_id))
    if row is None:
        return None
    row.status = status
    row.updated_at = datetime.now(timezone.utc)
    if telegram_message_id is not None:
        row.telegram_message_id = telegram_message_id
    if error is not None:
        row.error = error[:2000]
    if summary is not None:
        row.summary = summary
    session.flush()
    return _to_dto(row)


def update_summary(session: Session, item_id: str, summary: str) -> None:
    row = session.get(NewsItem, UUID(item_id))
    if row is None:
        return
    row.summary = summary
    if row.status == "new":
        row.status = "ready"
    row.updated_at = datetime.now(timezone.utc)
    session.flush()
