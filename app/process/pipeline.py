"""
Incremental pipeline:
  1. Load known (source, external_id) from Postgres
  2. Scrape feeds — only NEW posts (YouTube: title gate before transcript)
  3. YouTube rejects → mark skipped (no AI digest / no Telegram)
  4. Real news → AI digest → sendRichMessage + Source 🔗 button
"""

from __future__ import annotations

import logging

from app.agent.summarizer import digest_item
from app.agent.telegram import TelegramClient, TelegramError
from app.config import Settings
from app.database import repository as repo
from app.database.base import init_engine, session_scope
from app.models import PipelineResult
from app.process.filters import filter_items
from app.process.formatter import format_rich_markdown
from app.profile.store import load_profile
from app.scrapers import run_all_scrapers

logger = logging.getLogger(__name__)


def run_pipeline(settings: Settings) -> PipelineResult:
    init_engine(settings)
    result = PipelineResult()
    profile = load_profile(settings)
    chat_id = profile.telegram_chat_id or settings.telegram_chat_id

    # 1. What do we already have?
    with session_scope() as session:
        known_by_source = repo.known_external_ids(session)
        pending_before = repo.list_by_statuses(
            session,
            statuses=["new", "ready", "failed"],
            limit=1,
        )

    known_count = sum(len(v) for v in known_by_source.values())
    logger.info(
        "DB has %d known item(s) across %d source(s)",
        known_count,
        len(known_by_source),
    )

    # 2. Incremental scrape — scrapers skip known external_ids
    scraped_items = run_all_scrapers(settings, known_by_source=known_by_source)
    result.scraped = len(scraped_items)
    result.new_items = len(scraped_items)
    logger.info("Found %d new item(s) from feeds", result.new_items)

    # 3. Early exit: nothing new and nothing waiting to publish
    if not scraped_items and not pending_before:
        result.nothing_new = True
        logger.info("No new posts since last run — skipping AI digest and Telegram")
        return result

    # 4. Upsert; immediately skip YouTube title rejects (no digest/telegram)
    with session_scope() as session:
        for item in scraped_items:
            try:
                dto, created = repo.upsert_item(session, item)
                if created:
                    result.upserted += 1

                if item.extra.get("youtube_reject"):
                    reason = str(
                        item.extra.get("reject_reason") or "youtube: not AI news"
                    )
                    repo.set_status(session, dto.id, "skipped", error=reason[:2000])
                    result.skipped += 1
                    logger.info(
                        "Stored YouTube reject as skipped: %s",
                        item.title[:80],
                    )
            except Exception as exc:
                msg = f"Upsert failed for {item.url}: {exc}"
                logger.exception(msg)
                result.errors.append(msg)

    # 5. Candidates = new / ready / failed only (skipped rejects excluded).
    # Load enough rows so every source with pending work can be considered
    # (filter will diversify + apply max_posts_per_run).
    with session_scope() as session:
        candidates = repo.list_by_statuses(
            session,
            statuses=["new", "ready", "failed"],
            limit=max(100, profile.interests.max_posts_per_run * 10),
        )

    if not candidates:
        if result.skipped and not result.published:
            logger.info("Only YouTube non-news rejects this cycle — nothing to post")
        else:
            result.nothing_new = True
            logger.info("No publish candidates — done")
        return result

    # 6. Profile filter
    accepted, rejected = filter_items(candidates, profile)

    with session_scope() as session:
        for item, reason in rejected:
            if item.status != "published":
                repo.set_status(session, item.id, "skipped", error=reason)
                result.skipped += 1

    if not accepted:
        logger.info("All candidates filtered by profile — nothing to post")
        return result

    # 7. AI digest + Telegram with Source 🔗 button
    telegram = TelegramClient(settings)
    if not settings.dry_run:
        try:
            settings.require_telegram()
        except ValueError as exc:
            result.errors.append(str(exc))
            logger.error("%s", exc)
            return result

    for item in accepted:
        try:
            logger.info("Digesting new post: [%s] %s", item.source, item.title[:80])
            summary = digest_item(settings, item)

            with session_scope() as session:
                repo.update_summary(session, item.id, summary)
                updated = repo.get_by_id(session, item.id)
            if updated is None:
                continue

            item_for_post = updated.model_copy(update={"summary": summary})
            markdown = format_rich_markdown(item_for_post)
            message_id = telegram.send_rich_message(
                markdown,
                chat_id=chat_id or None,
                source_url=item.url,
            )
            with session_scope() as session:
                repo.set_status(
                    session,
                    item.id,
                    "published",
                    telegram_message_id=message_id,
                    error="",
                    summary=summary,
                )
            result.published += 1
            logger.info("Published: %s", item.title[:80])
        except (TelegramError, RuntimeError) as exc:
            logger.error("Telegram publish failed for %s: %s", item.id, exc)
            with session_scope() as session:
                repo.set_status(session, item.id, "failed", error=str(exc))
            result.failed += 1
            result.errors.append(str(exc))
        except Exception as exc:
            logger.exception("Publish pipeline error for %s", item.id)
            with session_scope() as session:
                repo.set_status(session, item.id, "failed", error=str(exc))
            result.failed += 1
            result.errors.append(str(exc))

    logger.info(
        "Pipeline done: new=%d upserted=%d published=%d skipped=%d failed=%d nothing_new=%s",
        result.new_items,
        result.upserted,
        result.published,
        result.skipped,
        result.failed,
        result.nothing_new,
    )
    return result
