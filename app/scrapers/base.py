"""Base scraper utilities — incremental walk until known id (or latest-only cold start)."""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from collections.abc import Callable
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from time import mktime
from typing import Any

import feedparser
import httpx

from app.config import Settings
from app.models import SourceItem, SourceName

logger = logging.getLogger(__name__)

# Safety cap when walking feeds with many simultaneous new posts
MAX_NEW_PER_FEED = 25


class BaseScraper(ABC):
    source: SourceName

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    @abstractmethod
    def fetch(self, known_ids: set[str] | None = None) -> list[SourceItem]:
        """
        Incremental fetch for this source.

        - No rows in DB for this source (known_ids empty): return only the *latest* item.
        - Source already has history: walk feed newest→oldest, collect until a known
          blog/video id appears, then stop (handles 4 posts published at once).
        """
        raise NotImplementedError


def fetch_url_text(url: str, timeout: float) -> str:
    headers = {
        "User-Agent": "AiNewsAggregator/0.1 (+https://github.com/local/ainewsaggregator)",
        "Accept": (
            "application/rss+xml, application/atom+xml, application/xml, "
            "text/xml, text/html, */*"
        ),
    }
    with httpx.Client(timeout=timeout, follow_redirects=True, headers=headers) as client:
        response = client.get(url)
        response.raise_for_status()
        return response.text


def parse_feed_datetime(entry: dict[str, Any]) -> datetime | None:
    if getattr(entry, "published_parsed", None) or entry.get("published_parsed"):
        parsed = entry.get("published_parsed") or getattr(entry, "published_parsed", None)
        if parsed:
            try:
                return datetime.fromtimestamp(mktime(parsed), tz=timezone.utc)
            except (OverflowError, ValueError, TypeError, OSError):
                pass
    for key in ("published", "updated", "created"):
        raw = entry.get(key)
        if not raw:
            continue
        try:
            dt = parsedate_to_datetime(raw)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except (TypeError, ValueError, IndexError):
            continue
    return None


def default_entry_id(entry: dict[str, Any]) -> str | None:
    title = (entry.get("title") or "").strip()
    link = (entry.get("link") or "").strip()
    if not title or not link:
        return None
    return (entry.get("id") or entry.get("guid") or link).strip()[:512] or None


def entry_to_source_item(
    entry: dict[str, Any],
    *,
    source: SourceName,
    external_id: str,
) -> SourceItem | None:
    title = (entry.get("title") or "").strip()
    link = (entry.get("link") or "").strip()
    if not title or not link:
        return None

    summary = None
    if entry.get("summary"):
        summary = str(entry.get("summary")).strip() or None
    elif entry.get("description"):
        summary = str(entry.get("description")).strip() or None

    if summary and "<" in summary:
        from bs4 import BeautifulSoup

        summary = BeautifulSoup(summary, "lxml").get_text(" ", strip=True)

    image_url = None
    media = entry.get("media_thumbnail") or entry.get("media_content")
    if media and isinstance(media, list) and media:
        image_url = media[0].get("url")

    categories: list[str] = []
    for tag in entry.get("tags") or []:
        term = tag.get("term") if isinstance(tag, dict) else None
        if term:
            categories.append(str(term))

    return SourceItem(
        source=source,
        external_id=external_id[:512],
        url=link,
        title=title,
        summary=summary,
        content=None,
        published_at=parse_feed_datetime(entry),
        image_url=image_url,
        extra={"categories": categories} if categories else {},
    )


def walk_feed_until_known(
    feed_xml: str,
    *,
    source: SourceName,
    known_ids: set[str],
    resolve_id: Callable[[dict[str, Any]], str | None] | None = None,
    max_new: int = MAX_NEW_PER_FEED,
) -> list[SourceItem]:
    """
    Walk RSS/Atom newest-first.

    Cold start (known_ids empty):
        Return only the single latest valid entry.

    Warm start (source already has DB rows):
        Collect consecutive new entries until the first known id, then stop.
        Example: 4 new blogs then a known one → return those 4.
    """
    parsed = feedparser.parse(feed_xml)
    entries = list(parsed.entries)
    if not entries:
        return []

    id_fn = resolve_id or default_entry_id
    cold_start = len(known_ids) == 0

    items: list[SourceItem] = []
    hit_known = False

    for entry in entries:
        try:
            ext_id = id_fn(entry)
            if not ext_id:
                continue

            if not cold_start and ext_id in known_ids:
                # Hit history — stop walking (don't skip past known to find older new)
                hit_known = True
                logger.info(
                    "%s: hit known id %s — stop walk (%d new so far)",
                    source,
                    ext_id[:80],
                    len(items),
                )
                break

            item = entry_to_source_item(entry, source=source, external_id=ext_id)
            if item is None:
                continue

            items.append(item)

            if cold_start:
                logger.info(
                    "%s: cold start — taking latest only: %s",
                    source,
                    item.title[:80],
                )
                break

            if len(items) >= max_new:
                logger.warning(
                    "%s: hit max_new=%d while walking; stopping",
                    source,
                    max_new,
                )
                break
        except Exception as exc:  # noqa: BLE001
            logger.warning("Skipping bad %s feed entry: %s", source, exc)

    # Multi-feed safety: if history exists for this source but this feed never
    # contained a known id, do not dump the entire feed as "new" (would flood
    # Telegram with old posts). Keep only the latest entry as a soft anchor.
    if not cold_start and not hit_known and len(items) > 1:
        logger.warning(
            "%s: walked %d entries with no known id match — "
            "keeping latest only (multi-feed / missing-anchor guard)",
            source,
            len(items),
        )
        items = items[:1]

    return items


# Back-compat name used by older call sites
def parse_rss_entries(
    feed_xml: str,
    *,
    source: SourceName,
    limit: int = 30,
    known_ids: set[str] | None = None,
) -> list[SourceItem]:
    return walk_feed_until_known(
        feed_xml,
        source=source,
        known_ids=known_ids or set(),
        max_new=limit,
    )
