"""
YouTube title gate: only AI *news* — drop tutorials, challenges, marathons, etc.

Flow for each new video:
  1. Cheap heuristic reject (obvious tutorials / non-news)
  2. AI (LLM) classification of the title
  3. If not AI news → drop (do not fetch transcript / digest)
"""

from __future__ import annotations

import json
import logging
import re
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field

from app.config import Settings

logger = logging.getLogger(__name__)


class YoutubeTitleVerdict(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    is_ai_news: bool
    reason: str = Field(min_length=1)
    method: Literal["heuristic_reject", "heuristic_accept", "llm", "llm_fallback_reject"]


# Hard rejects — tutorials, courses, challenges, entertainment (not news)
_TUTORIAL_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(p, re.I)
    for p in (
        r"\btutorial(s)?\b",
        r"\bhow\s+to\b",
        r"\bcrash\s*course\b",
        r"\bcourse\b",
        r"\bmasterclass\b",
        r"\bbootcamp\b",
        r"\blearn\b.{0,20}\b(ai|python|coding|ml|llm)\b",
        r"\bfor\s+beginners?\b",
        r"\bcomplete\s+guide\b",
        r"\bfull\s+course\b",
        r"\bwalkthrough\b",
        r"\bstep\s*by\s*step\b",
        r"\bhands[-\s]?on\b",
        r"\bmarathon\b",
        r"\b\d+\s*hr(s)?\b",
        r"\b\d+\s*hour(s)?\b",
        r"\bcoding\s+challenge\b",
        r"\bcode\s+challenge\b",
        r"\bchallenge\b",
        r"\bleetcode\b",
        r"\bhackathon\b",
        r"\bproject\s+build\b",
        r"\bbuild\s+(a|an|your|with)\b",
        r"\bfrom\s+scratch\b",
        r"\b100\s*days?\b",
        r"\bday\s+\d+\b",
        r"\bvlog\b",
        r"\bpodcast\b",
        r"\breaction\b",
        r"\bmukbang\b",
        r"\bgiveaway\b",
        r"\blive\s+coding\b",
        r"\bpair\s+programming\b",
        r"\bexplained\s+(in|for|simply)\b",
        r"\bin\s+\d+\s*minutes?\b",
        r"\bvs\s+code\s+setup\b",
        r"\bsetup\s+guide\b",
        r"\binstall(ation)?\s+guide\b",
        r"\bpractice\b",
        r"\binterview\s+prep\b",
        r"\bsystem\s+design\s+(interview|course)\b",
    )
)

# Strong news signals (title only)
_NEWS_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(p, re.I)
    for p in (
        r"\b(announc|launch|releas|introduc|unveil|debut)\w*\b",
        r"\b(breaking|just\s+in|news)\b",
        r"\b(open\s*ai|openai|anthropic|claude|xai|grok|google\s+deepmind|deepmind|meta\s+ai|mistral|cohere)\b",
        r"\b(gpt[-\s]?\d|o\d|gemini|llama|claude\s+\d)\b",
        r"\b(model|api|benchmark|funding|acquisition|partnership|lawsuit|regulation|safety)\b",
        r"\b(shipped|shipping|now\s+available|generally\s+available|ga\b|preview)\b",
        r"\b(sora|dall-?e|chatgpt|copilot)\b",
    )
)

_SYSTEM_PROMPT = """\
You classify YouTube video titles for an AI *news* aggregator channel.

Accept ONLY if the title is about real AI/industry NEWS:
- product launches, model releases, research paper announcements, company news
- funding, acquisitions, regulation, major partnerships, safety incidents
- official announcements from OpenAI, Anthropic, xAI/Grok, Google, Meta, etc.

REJECT (is_ai_news=false) if it is ANY of:
- tutorials, courses, how-tos, crash courses, masterclasses
- coding challenges, marathons, "N hour" streams, leetcode, practice
- build-along projects, "learn AI", beginner guides, tips & tricks
- vlogs, podcasts, reactions, entertainment, live coding sessions
- general tech that is not AI-related news

When unsure between tutorial and news, REJECT.

Respond with JSON only, no markdown:
{"is_ai_news": true|false, "reason": "short reason"}
"""


def _heuristic_verdict(title: str) -> YoutubeTitleVerdict | None:
    """Return a decisive verdict from heuristics, or None to defer to LLM."""
    t = title.strip()
    if not t:
        return YoutubeTitleVerdict(
            is_ai_news=False,
            reason="empty title",
            method="heuristic_reject",
        )

    for pat in _TUTORIAL_PATTERNS:
        if pat.search(t):
            return YoutubeTitleVerdict(
                is_ai_news=False,
                reason=f"title matches non-news pattern: {pat.pattern}",
                method="heuristic_reject",
            )

    news_hits = sum(1 for pat in _NEWS_PATTERNS if pat.search(t))
    # Strong news signal with no tutorial pattern → accept without LLM spend optional
    # Still prefer LLM when available for accuracy; only auto-accept if very clear
    if news_hits >= 2:
        return YoutubeTitleVerdict(
            is_ai_news=True,
            reason=f"strong news signals in title ({news_hits})",
            method="heuristic_accept",
        )

    return None  # need LLM or conservative fallback


def _llm_classify(
    settings: Settings,
    title: str,
    *,
    video_id: str | None = None,
) -> YoutubeTitleVerdict | None:
    if not settings.llm_api_key.strip() or not settings.llm_base_url.strip():
        return None
    if not settings.llm_model.strip():
        return None

    url = settings.llm_base_url.rstrip("/") + "/chat/completions"
    user_parts = [f"Title: {title}"]
    if video_id:
        user_parts.append(f"Video ID: {video_id}")
        user_parts.append(f"URL: https://www.youtube.com/watch?v={video_id}")
    payload = {
        "model": settings.llm_model,
        "temperature": 0.0,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {
                "role": "user",
                "content": "Classify this YouTube video:\n\n" + "\n".join(user_parts),
            },
        ],
    }
    headers = {
        "Authorization": f"Bearer {settings.llm_api_key}",
        "Content-Type": "application/json",
    }
    try:
        with httpx.Client(timeout=settings.http_timeout_seconds) as client:
            response = client.post(url, json=payload, headers=headers)
            response.raise_for_status()
            data = response.json()
            raw = (
                data.get("choices", [{}])[0]
                .get("message", {})
                .get("content", "")
                .strip()
            )
            # Strip accidental markdown fences
            if raw.startswith("```"):
                raw = re.sub(r"^```(?:json)?\s*", "", raw)
                raw = re.sub(r"\s*```$", "", raw)
            parsed = json.loads(raw)
            is_news = bool(parsed.get("is_ai_news"))
            reason = str(parsed.get("reason") or "llm classification").strip() or "llm"
            return YoutubeTitleVerdict(
                is_ai_news=is_news,
                reason=reason[:500],
                method="llm",
            )
    except Exception as exc:
        logger.warning("YouTube title LLM classify failed: %s", exc)
        return None


def classify_youtube_title(
    settings: Settings,
    title: str,
    *,
    video_id: str | None = None,
) -> YoutubeTitleVerdict:
    """
    Decide if a YouTube title is AI *news* worth ingesting.

    Order: heuristic hard-reject → LLM (title + video_id) → conservative fallback.
    """
    # 1) Instant drop for tutorials / challenges / marathons
    early = _heuristic_verdict(title)
    if early is not None and not early.is_ai_news:
        return early

    # 2) AI classification (title + video_id context)
    llm = _llm_classify(settings, title, video_id=video_id)
    if llm is not None:
        return llm

    # 3) No LLM: only accept if heuristics already said strong news
    if early is not None and early.is_ai_news:
        return early

    # 4) Conservative: drop when unsure and no AI available
    news_hits = sum(1 for pat in _NEWS_PATTERNS if pat.search(title))
    if news_hits >= 1:
        return YoutubeTitleVerdict(
            is_ai_news=True,
            reason=f"fallback: weak news signal without LLM ({news_hits})",
            method="heuristic_accept",
        )

    return YoutubeTitleVerdict(
        is_ai_news=False,
        reason="not clearly AI news (no LLM; conservative drop)",
        method="llm_fallback_reject",
    )
