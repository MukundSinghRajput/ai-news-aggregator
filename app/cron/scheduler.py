"""Interval-based scrape scheduler."""

from __future__ import annotations

import logging
import time

from app.config import Settings
from app.process.pipeline import run_pipeline

logger = logging.getLogger(__name__)


def run_once(settings: Settings) -> None:
    logger.info("Starting one-shot pipeline run")
    result = run_pipeline(settings)
    logger.info("One-shot complete: %s", result.model_dump())


def run_forever(settings: Settings, interval_minutes: int) -> None:
    if interval_minutes < 1:
        raise ValueError("interval_minutes must be >= 1")

    seconds = interval_minutes * 60
    hours = interval_minutes / 60
    logger.info(
        "Starting scheduler: scrape every %d minute(s) (%.1f hour(s))",
        interval_minutes,
        hours,
    )

    while True:
        started = time.monotonic()
        try:
            result = run_pipeline(settings)
            logger.info("Cycle complete: %s", result.model_dump())
        except Exception:
            logger.exception("Pipeline cycle failed")

        elapsed = time.monotonic() - started
        sleep_for = max(0.0, seconds - elapsed)
        logger.info("Sleeping %.0f seconds until next scrape", sleep_for)
        try:
            time.sleep(sleep_for)
        except KeyboardInterrupt:
            logger.info("Scheduler stopped by user")
            raise
