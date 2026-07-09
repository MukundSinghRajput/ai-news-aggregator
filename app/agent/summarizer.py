"""AI digest / summarization — only called for brand-new posts."""

from __future__ import annotations

import logging
import re

import httpx

from app.config import Settings
from app.models import NewsItemDTO, SourceItem

logger = logging.getLogger(__name__)


def _clean_text(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def extractive_summary(
    *,
    title: str,
    summary: str | None,
    content: str | None,
    max_chars: int = 600,
) -> str:
    if summary and summary.strip():
        s = _clean_text(summary)
        return s if len(s) <= max_chars else s[: max_chars - 1] + "…"

    if content and content.strip():
        text = _clean_text(content)
        sentences = re.split(r"(?<=[.!?])\s+", text)
        built: list[str] = []
        total = 0
        for sent in sentences:
            if not sent:
                continue
            if total + len(sent) + 1 > max_chars and built:
                break
            built.append(sent)
            total += len(sent) + 1
            if total >= max_chars * 0.6 and len(built) >= 2:
                break
        if built:
            out = " ".join(built)
            return out if len(out) <= max_chars else out[: max_chars - 1] + "…"
        return text[:max_chars] + ("…" if len(text) > max_chars else "")

    return title


def llm_digest(
    settings: Settings,
    *,
    title: str,
    body: str,
    source: str,
    video_id: str | None = None,
    url: str | None = None,
) -> str | None:
    """Ask the LLM for a short channel-ready digest of a new post."""
    if not settings.llm_api_key.strip() or not settings.llm_base_url.strip():
        return None
    if not settings.llm_model.strip():
        return None

    api_url = settings.llm_base_url.rstrip("/") + "/chat/completions"
    prompt_body = body[:6000]
    meta = [f"Source: {source}", f"Title: {title}"]
    if video_id:
        meta.append(f"YouTube video_id: {video_id}")
        meta.append(f"Watch: https://www.youtube.com/watch?v={video_id}")
    if url:
        meta.append(f"URL: {url}")
    payload = {
        "model": settings.llm_model,
        "temperature": 0.3,
        "messages": [
            {
                "role": "system",
                "content": (
                    "You are an AI news editor for a Telegram channel. "
                    "Given a new post, write a tight digest: 2–4 sentences covering "
                    "what shipped, why it matters, and any key numbers or product names. "
                    "Plain prose only — no hashtags, no bullet spam, no hype."
                ),
            },
            {
                "role": "user",
                "content": "\n".join(meta) + f"\n\nContent:\n{prompt_body}",
            },
        ],
    }
    headers = {
        "Authorization": f"Bearer {settings.llm_api_key}",
        "Content-Type": "application/json",
    }
    try:
        with httpx.Client(timeout=settings.http_timeout_seconds) as client:
            response = client.post(api_url, json=payload, headers=headers)
            response.raise_for_status()
            data = response.json()
            content = (
                data.get("choices", [{}])[0]
                .get("message", {})
                .get("content", "")
                .strip()
            )
            return content or None
    except Exception as exc:
        logger.warning("LLM digest failed: %s", exc)
        return None


def digest_item(settings: Settings, item: NewsItemDTO | SourceItem) -> str:
    """
    Produce a digest for a *new* item only.
    Prefers LLM when configured; falls back to extractive summary.
    YouTube digests include video_id for better context.
    """
    body = item.content or item.summary or ""
    video_id = None
    if isinstance(item.extra, dict):
        raw = item.extra.get("video_id")
        if raw:
            video_id = str(raw)
    if settings.llm_api_key.strip() and body:
        llm = llm_digest(
            settings,
            title=item.title,
            body=body,
            source=item.source,
            video_id=video_id,
            url=item.url,
        )
        if llm:
            return llm
    return extractive_summary(
        title=item.title,
        summary=item.summary,
        content=item.content,
    )


# Back-compat alias
def summarize_item(settings: Settings, item: NewsItemDTO | SourceItem) -> str:
    return digest_item(settings, item)
