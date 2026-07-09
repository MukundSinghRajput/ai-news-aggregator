"""Grok / xAI news scraper — latest-only cold start, walk until known id."""

from __future__ import annotations

import logging
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from app.models import SourceItem
from app.scrapers.base import BaseScraper, fetch_url_text, walk_feed_until_known

logger = logging.getLogger(__name__)


class GrokBlogScraper(BaseScraper):
    source = "grok"

    def fetch(self, known_ids: set[str] | None = None) -> list[SourceItem]:
        known = known_ids or set()
        url = self.settings.grok_rss_url
        mode = "cold-start (latest only)" if not known else f"walk until known ({len(known)} ids)"
        try:
            logger.info("Fetching Grok/xAI RSS [%s]: %s", mode, url)
            xml = fetch_url_text(url, self.settings.http_timeout_seconds)
            items = walk_feed_until_known(xml, source="grok", known_ids=known)
            if items:
                logger.info("Grok RSS: %d new item(s)", len(items))
                return items
            if known:
                logger.info("Grok: no new RSS items; skipping HTML fallback")
                return []
            logger.warning("Grok RSS empty on cold start; trying HTML fallback")
        except Exception as exc:
            logger.warning("Grok RSS failed (%s); trying HTML fallback", exc)

        return self._scrape_html(known)

    def _scrape_html(self, known: set[str]) -> list[SourceItem]:
        news_url = self.settings.xai_news_url.rstrip("/")
        html = fetch_url_text(news_url, self.settings.http_timeout_seconds)
        soup = BeautifulSoup(html, "lxml")
        cold = len(known) == 0
        items: list[SourceItem] = []
        seen: set[str] = set()

        for a in soup.find_all("a", href=True):
            href = a["href"]
            if "/news/" not in href and not href.startswith("/news"):
                continue
            full = urljoin(news_url + "/", href).split("?")[0].rstrip("/")
            if full.rstrip("/") in {news_url, "https://x.ai/news"}:
                continue
            path = full.replace("https://x.ai", "").replace("http://x.ai", "")
            if path.count("/") < 2:
                continue
            if full in seen:
                continue
            if not cold and full in known:
                # Warm start: first known link in page order → stop
                break
            title = a.get_text(" ", strip=True)
            if not title or len(title) < 5:
                continue
            seen.add(full)
            try:
                items.append(
                    SourceItem(
                        source="grok",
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
                logger.debug("Skip grok link: %s", exc)

            if cold:
                break
            if len(items) >= 25:
                break

        logger.info("Grok HTML fallback: %d new item(s)", len(items))
        return items
