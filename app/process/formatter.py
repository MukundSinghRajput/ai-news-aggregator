"""Format news items as Telegram Rich Markdown."""

from __future__ import annotations

from app.models import NewsItemDTO

SOURCE_LABELS: dict[str, str] = {
    "openai": "OpenAI",
    "claude": "Claude",
    "grok": "Grok / xAI",
    "youtube": "YouTube",
}

SOURCE_EMOJI: dict[str, str] = {
    "openai": "🟢",
    "claude": "🟠",
    "grok": "⚫",
    "youtube": "▶️",
}


def _escape_md_link_text(text: str) -> str:
    """Escape brackets in link labels for markdown links."""
    return text.replace("[", "\\[").replace("]", "\\]")


def format_rich_markdown(item: NewsItemDTO) -> str:
    """
    Body for Telegram rich message.
    Source URL is sent separately as an inline "Source 🔗" button.
    """
    label = SOURCE_LABELS.get(item.source, item.source.title())
    emoji = SOURCE_EMOJI.get(item.source, "📰")
    title = item.title.strip()
    summary = (item.summary or "").strip()
    if not summary:
        summary = title

    if len(summary) > 2500:
        summary = summary[:2499] + "…"

    lines: list[str] = [
        f"# {emoji} {label}",
        "",
        f"## {_escape_md_link_text(title)}",
        "",
        summary,
        "",
    ]

    if item.published_at is not None:
        date_str = item.published_at.strftime("%Y-%m-%d %H:%M UTC")
        lines.append(f"- **Published:** {date_str}")

    kind = "YouTube" if item.source == "youtube" else "Blog"
    lines.append(f"- **Type:** {kind}")
    lines.append("")

    if item.image_url:
        lines.append(f'![]({item.image_url} "cover")')
        lines.append("")

    return "\n".join(lines)
