"""News scrapers registry — incremental (only unknown items)."""

from __future__ import annotations

import logging

from app.config import Settings
from app.models import SourceItem
from app.scrapers.claude_blog import ClaudeBlogScraper
from app.scrapers.grok_blog import GrokBlogScraper
from app.scrapers.openai_blog import OpenAIBlogScraper
from app.scrapers.youtube import YouTubeScraper

logger = logging.getLogger(__name__)


def run_all_scrapers(
    settings: Settings,
    known_by_source: dict[str, set[str]] | None = None,
) -> list[SourceItem]:
    """
    Run all scrapers, passing per-source known external_ids so already-stored
    posts are not re-processed (no re-digest, no re-transcript).
    """
    known_by_source = known_by_source or {}
    scrapers = [
        OpenAIBlogScraper(settings),
        ClaudeBlogScraper(settings),
        GrokBlogScraper(settings),
        YouTubeScraper(settings),
    ]
    items: list[SourceItem] = []
    for scraper in scrapers:
        try:
            known = known_by_source.get(scraper.source, set())
            batch = scraper.fetch(known_ids=known)
            items.extend(batch)
        except Exception:
            logger.exception(
                "Scraper %s failed",
                getattr(scraper, "source", type(scraper).__name__),
            )
    return items
