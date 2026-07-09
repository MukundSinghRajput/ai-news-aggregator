#!/usr/bin/env python3
"""AI News Aggregator client.

Examples:
  python main.py migrate
  python main.py --once
  python main.py --interval 360   # every 6 hours
  python main.py                  # uses SCRAPE_INTERVAL_MINUTES from .env (default 360)
"""

from __future__ import annotations

import argparse
import logging
import sys


def _configure_logging(verbose: bool) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ainews",
        description="AI News Aggregator — scrape blogs & YouTube, post to Telegram",
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Debug logging",
    )

    sub = parser.add_subparsers(dest="command")
    sub.add_parser("migrate", help="Create / update database tables")

    parser.add_argument(
        "--interval",
        "-i",
        type=int,
        default=None,
        metavar="MINUTES",
        help=(
            "Scrape interval in minutes when not using --once. "
            "Defaults to SCRAPE_INTERVAL_MINUTES from .env (typically 360 = 6h)."
        ),
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run a single scrape→publish cycle and exit",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    _configure_logging(args.verbose)

    from app.config import Settings

    settings = Settings()

    if args.command == "migrate":
        from app.database.migrate import migrate

        migrate(settings)
        print("Migration complete.")
        return 0

    from app.cron.scheduler import run_forever, run_once

    if args.once:
        run_once(settings)
        return 0

    interval = (
        args.interval
        if args.interval is not None
        else settings.scrape_interval_minutes
    )
    if interval < 1:
        parser.error("--interval / SCRAPE_INTERVAL_MINUTES must be >= 1")

    try:
        run_forever(settings, interval_minutes=interval)
    except KeyboardInterrupt:
        print("\nStopped.")
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
