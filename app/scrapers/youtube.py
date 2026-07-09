"""
YouTube channel RSS scraper.

Incremental (same as blogs, keyed by video_id):
  - No videos for source in DB → only the *latest* video per channel
  - History exists → walk newest→oldest until a known video_id, then stop
    (covers 4 videos posted together)

For each *new* video in that window:
  1. Title + video_id → AI/heuristic news gate
  2. If news → transcript + return for digest (video_id passed to AI)
  3. If not → reject stub so DB skips forever
"""

from __future__ import annotations

import logging
import re
from typing import Any

from app.agent.youtube_classifier import classify_youtube_title
from app.models import SourceItem
from app.scrapers.base import (
    BaseScraper,
    fetch_url_text,
    walk_feed_until_known,
)

logger = logging.getLogger(__name__)

CHANNEL_FEED = "https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"
VIDEO_ID_RE = re.compile(
    r"(?:v=|/videos/|youtu\.be/|/shorts/)([A-Za-z0-9_-]{6,})",
)


def extract_video_id(url: str) -> str | None:
    match = VIDEO_ID_RE.search(url)
    return match.group(1) if match else None


def _resolve_video_id(entry: dict[str, Any]) -> str | None:
    link = (entry.get("link") or "").strip()
    if not link or not (entry.get("title") or "").strip():
        return None
    vid = extract_video_id(link)
    if vid:
        return vid[:512]
    # yt:videoId sometimes present in atom
    yt_id = entry.get("yt_videoid") or entry.get("yt:videoid")
    if yt_id:
        return str(yt_id).strip()[:512]
    return None


def fetch_transcript(video_id: str, max_chars: int) -> str | None:
    try:
        from youtube_transcript_api import YouTubeTranscriptApi
    except ImportError:
        logger.error("youtube-transcript-api not installed")
        return None

    try:
        api = YouTubeTranscriptApi()
        fetched = api.fetch(video_id, languages=["en", "en-US", "en-GB"])
        snippets: list[str] = []
        for snip in fetched:
            text = getattr(snip, "text", None)
            if text is None and isinstance(snip, dict):
                text = snip.get("text")
            if text:
                snippets.append(str(text))
        full = " ".join(snippets).strip()
        if not full:
            return None
        if len(full) > max_chars:
            return full[:max_chars] + "…"
        return full
    except Exception as exc:  # noqa: BLE001
        logger.warning("Transcript unavailable for %s: %s", video_id, exc)
        return None


class YouTubeScraper(BaseScraper):
    source = "youtube"

    def fetch(self, known_ids: set[str] | None = None) -> list[SourceItem]:
        channels = self.settings.youtube_channels()
        if not channels:
            logger.info("No YOUTUBE_CHANNEL_IDS configured; skipping YouTube")
            return []

        known = known_ids or set()
        all_items: list[SourceItem] = []
        dropped = 0

        for channel_id in channels:
            try:
                feed_url = CHANNEL_FEED.format(channel_id=channel_id)
                mode = (
                    "cold-start (latest only)"
                    if not known
                    else f"walk until known video_id ({len(known)} ids)"
                )
                logger.info("Fetching YouTube feed [%s]: %s", mode, feed_url)
                xml = fetch_url_text(feed_url, self.settings.http_timeout_seconds)

                # Walk by video_id until known (or latest-only if empty DB)
                candidates = walk_feed_until_known(
                    xml,
                    source="youtube",
                    known_ids=known,
                    resolve_id=_resolve_video_id,
                )

                for item in candidates:
                    video_id = item.external_id
                    title = item.title.strip()

                    # --- Title + video_id gate: AI news only ---
                    verdict = classify_youtube_title(
                        self.settings,
                        title,
                        video_id=video_id,
                    )
                    if not verdict.is_ai_news:
                        dropped += 1
                        logger.info(
                            "Drop YouTube (not AI news) [%s] id=%s: %r — %s",
                            verdict.method,
                            video_id,
                            title[:100],
                            verdict.reason,
                        )
                        try:
                            all_items.append(
                                SourceItem(
                                    source="youtube",
                                    external_id=video_id,
                                    url=item.url,
                                    title=title,
                                    summary=None,
                                    content=None,
                                    published_at=item.published_at,
                                    image_url=item.image_url,
                                    extra={
                                        "channel_id": channel_id,
                                        "video_id": video_id,
                                        "youtube_reject": True,
                                        "reject_reason": verdict.reason,
                                        "reject_method": verdict.method,
                                    },
                                )
                            )
                        except Exception as exc:  # noqa: BLE001
                            logger.warning("Invalid reject stub: %s", exc)
                        continue

                    logger.info(
                        "YouTube AI news accepted [%s] id=%s: %r — %s",
                        verdict.method,
                        video_id,
                        title[:100],
                        verdict.reason,
                    )

                    data: dict[str, Any] = item.model_dump()
                    data["external_id"] = video_id
                    data["extra"] = {
                        **item.extra,
                        "channel_id": channel_id,
                        "video_id": video_id,
                        "youtube_reject": False,
                        "classify_reason": verdict.reason,
                        "classify_method": verdict.method,
                    }
                    transcript = fetch_transcript(
                        video_id,
                        self.settings.max_transcript_chars,
                    )
                    if transcript:
                        data["content"] = transcript
                        if not data.get("summary"):
                            data["summary"] = transcript[:400] + (
                                "…" if len(transcript) > 400 else ""
                            )
                    try:
                        all_items.append(SourceItem.model_validate(data))
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("Invalid youtube item: %s", exc)
            except Exception as exc:
                logger.exception("YouTube channel %s failed: %s", channel_id, exc)

        kept = sum(1 for i in all_items if not i.extra.get("youtube_reject"))
        logger.info(
            "YouTube: %d news item(s) kept, %d dropped as non-news",
            kept,
            dropped,
        )
        return all_items
