"""Claude / Anthropic scraper — multi-feed walk until known id."""

from __future__ import annotations

import logging
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from app.models import SourceItem
from app.scrapers.base import BaseScraper, fetch_url_text, walk_feed_until_known

logger = logging.getLogger(__name__)


class ClaudeBlogScraper(BaseScraper):
    source = "claude"

    def fetch(self, known_ids: set[str] | None = None) -> list[SourceItem]:
        feeds = self.settings.claude_feeds()
        known = known_ids or set()
        cold = len(known) == 0
        items: list[SourceItem] = []
        seen_ids: set[str] = set()

        for url in feeds:
            try:
                mode = "cold-start (latest only)" if cold else f"walk until known ({len(known)} ids)"
                logger.info("Fetching Claude/Anthropic RSS [%s]: %s", mode, url)
                xml = fetch_url_text(url, self.settings.http_timeout_seconds)
                batch = walk_feed_until_known(xml, source="claude", known_ids=known)
                for item in batch:
                    if item.external_id in seen_ids or item.external_id in known:
                        continue
                    seen_ids.add(item.external_id)
                    extra = {**item.extra, "feed_url": url}
                    items.append(item.model_copy(update={"extra": extra}))
                logger.info("Claude feed %s: %d new item(s)", url, len(batch))
            except Exception as exc:
                logger.warning("Claude RSS failed for %s: %s", url, exc)

        # Cold start: keep latest *per feed* so each feed has a warm-walk anchor
        # next run (a single global latest left other feeds without known ids → flood).
        if cold and items:
            logger.info(
                "Claude cold start: kept %d latest item(s) (one per feed with data)",
                len(items),
            )

        if items:
            logger.info("Claude total new (deduped): %d", len(items))
            return items

        if known:
            logger.info("Claude: no new RSS items; skipping HTML fallback")
            return []

        logger.warning("Claude RSS empty on cold start; trying HTML fallback")
        return self._scrape_html(known)

    def _scrape_html(self, known: set[str]) -> list[SourceItem]:
        blog_url = self.settings.claude_blog_url.rstrip("/")
        html = fetch_url_text(blog_url, self.settings.http_timeout_seconds)
        soup = BeautifulSoup(html, "lxml")
        cold = len(known) == 0
        items: list[SourceItem] = []
        seen: set[str] = set()

        for a in soup.find_all("a", href=True):
            href = a["href"]
            if "/blog/" not in href:
                continue
            full = urljoin(blog_url + "/", href).split("?")[0].rstrip("/")
            if full.rstrip("/") == blog_url:
                continue
            if full in seen:
                continue
            if not cold and full in known:
                break
            title = a.get_text(" ", strip=True)
            if not title or len(title) < 8:
                continue
            seen.add(full)
            try:
                items.append(
                    SourceItem(
                        source="claude",
                        external_id=full[:512],
                        url=full,
                        title=title[:500],
                        summary=None,
                        content=None,
                        published_at=None,
                        image_url=None,
                        extra={"via": "html_fallback"},
                    )
                )
            except Exception as exc:  # noqa: BLE001
                logger.debug("Skip claude link: %s", exc)

            if cold:
                break
            if len(items) >= 25:
                break

        logger.info("Claude HTML fallback: %d new item(s)", len(items))
        return items
