"""OpenAI news/blog RSS scraper — latest-only cold start, walk until known id."""

from __future__ import annotations

import logging

from app.models import SourceItem
from app.scrapers.base import BaseScraper, fetch_url_text, walk_feed_until_known

logger = logging.getLogger(__name__)


class OpenAIBlogScraper(BaseScraper):
    source = "openai"

    def fetch(self, known_ids: set[str] | None = None) -> list[SourceItem]:
        known = known_ids or set()
        url = self.settings.openai_rss_url
        mode = "cold-start (latest only)" if not known else f"walk until known ({len(known)} ids)"
        logger.info("Fetching OpenAI RSS [%s]: %s", mode, url)
        xml = fetch_url_text(url, self.settings.http_timeout_seconds)
        items = walk_feed_until_known(xml, source="openai", known_ids=known)
        logger.info("OpenAI: %d new item(s)", len(items))
        return items
