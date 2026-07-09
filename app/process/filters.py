"""Apply user profile interests to news items."""

from __future__ import annotations

import logging
import re
from collections import defaultdict

from app.models import NewsItemDTO, SourceName
from app.profile.models import Profile

logger = logging.getLogger(__name__)

# Prefer covering every source in a run, then fill remaining slots.
_SOURCE_ORDER: tuple[SourceName, ...] = ("openai", "claude", "grok", "youtube")


def _relevance_score(item: NewsItemDTO, keywords: list[str]) -> float:
    if not keywords:
        return 1.0
    haystack = f"{item.title} {item.summary or ''} {' '.join(str(v) for v in (item.extra or {}).values())}".lower()
    hits = 0
    for kw in keywords:
        kw = kw.strip().lower()
        if not kw:
            continue
        if re.search(rf"\b{re.escape(kw)}\b", haystack) or kw in haystack:
            hits += 1
    if hits == 0:
        return 0.0
    return min(1.0, hits / max(1, len(keywords)) + 0.3 * hits)


def _recency_key(item: NewsItemDTO) -> float:
    if item.published_at is not None:
        return item.published_at.timestamp()
    return 0.0


def should_include(item: NewsItemDTO, profile: Profile) -> tuple[bool, float, str]:
    """
    Returns (include, score, reason).
    Empty keywords means accept all (subject to source rules).
    """
    interests = profile.interests

    if item.source == "youtube" and not interests.include_youtube:
        return False, 0.0, "youtube disabled in profile"

    if interests.sources is not None and item.source not in interests.sources:
        return False, 0.0, f"source {item.source} not in allowed sources"

    score = _relevance_score(item, interests.keywords)
    if interests.keywords and score < interests.min_relevance:
        # When keywords set and min_relevance > 0, require match
        if interests.min_relevance > 0 and score < interests.min_relevance:
            return False, score, "below min_relevance"
        # When keywords set with min_relevance=0, require at least one hit
        if score <= 0.0:
            return False, score, "no keyword match"

    return True, score, "ok"


def filter_items(
    items: list[NewsItemDTO],
    profile: Profile,
) -> tuple[list[NewsItemDTO], list[tuple[NewsItemDTO, str]]]:
    """
    Split into (accepted_for_this_run, rejected_with_reason).

    Items over max_posts_per_run are deferred (not rejected) so they remain
    queued for a later cycle. Only profile mismatches are hard-rejected.

    Selection prefers **source diversity** (one from each source first, newest
    within source), so a single run can publish OpenAI + Claude + Grok + YouTube
    instead of draining one source's queue under a small cap.
    """
    accepted: list[NewsItemDTO] = []
    rejected: list[tuple[NewsItemDTO, str]] = []

    scored: list[tuple[float, NewsItemDTO]] = []
    for item in items:
        ok, score, reason = should_include(item, profile)
        if ok:
            scored.append((score, item))
        else:
            rejected.append((item, reason))

    # Within each source: higher relevance, then newer first
    by_source: dict[str, list[NewsItemDTO]] = defaultdict(list)
    for score, item in sorted(
        scored,
        key=lambda pair: (pair[0], _recency_key(pair[1])),
        reverse=True,
    ):
        by_source[item.source].append(item)

    cap = profile.interests.max_posts_per_run
    taken_ids: set[str] = set()

    # Pass 1 — one item per source (covers all scrapers in one cycle)
    for source in _SOURCE_ORDER:
        if len(accepted) >= cap:
            break
        queue = by_source.get(source) or []
        if not queue:
            continue
        item = queue.pop(0)
        accepted.append(item)
        taken_ids.add(item.id)

    # Pass 2 — fill remaining slots: newest remaining across sources
    rest: list[NewsItemDTO] = []
    for source in _SOURCE_ORDER:
        rest.extend(by_source.get(source) or [])
    # Any unexpected source names
    for source, queue in by_source.items():
        if source not in _SOURCE_ORDER:
            rest.extend(queue)
    rest.sort(key=_recency_key, reverse=True)

    for item in rest:
        if len(accepted) >= cap:
            break
        if item.id in taken_ids:
            continue
        accepted.append(item)
        taken_ids.add(item.id)

    deferred = max(0, len(scored) - len(accepted))
    logger.info(
        "Profile filter: %d accepted this run (%s), %d rejected, %d deferred (cap=%d)",
        len(accepted),
        ", ".join(f"{i.source}" for i in accepted) or "none",
        len(rejected),
        deferred,
        cap,
    )
    return accepted, rejected
