# PLAN.md — AI News Aggregator

## Context

Build a Python app that:

1. Fetches the latest AI news from **OpenAI**, **Claude/Anthropic**, and **Grok/xAI** blogs
2. Pulls new videos from configured **YouTube** channels, extracts transcripts via **`youtube-transcript-api`**
3. Stores items in **PostgreSQL** with **SQLAlchemy 2.x** (dedupe + delivery state)
4. Posts new items to a **Telegram channel** using Bot API **10.1** [`sendRichMessage`](https://core.telegram.org/bots/api#sendrichmessage)

**Design constraints:**

- **Strict runtime validation** with **Pydantic** on domain/API models (no dataclasses)
- Package root is **`app/`**
- Modules: `agent`, `database`, `process`, `profile`, `scrapers`, `cron`
- **`main.py`** takes a **scrape interval** argument

## Architecture

```
main.py --interval 30
    → app/cron/scheduler.py
    → app/scrapers/*
    → app/database/*
    → app/process/*  (+ app/profile/*)
    → app/agent/*    (Telegram sendRichMessage, summarizer)
```

## Layout

```
app/
  agent/       # telegram.py, summarizer.py
  database/    # base, models, repository, migrate
  process/     # pipeline, filters, formatter
  profile/     # interest models + store
  scrapers/    # openai, claude, grok, youtube
  cron/        # interval scheduler
  config.py
  models.py    # SourceItem, Telegram payloads, etc.
main.py
```

## CLI

```bash
python main.py migrate
python main.py --once
python main.py --interval 30
python main.py -i 15
```

## Sources

| Source | Feed |
|--------|------|
| OpenAI | `https://openai.com/news/rss.xml` |
| Claude | community RSS + HTML fallback on claude.com/blog |
| Grok | community RSS + HTML fallback on x.ai/news |
| YouTube | channel Atom + `youtube-transcript-api` |

## Telegram

`POST /sendRichMessage` with `rich_message.markdown` (Rich Markdown). Fallback to `sendMessage` HTML if needed.

## Profile

`profile.json` controls keywords, allowed sources, YouTube toggle, max posts per run.

## Verification

1. Configure `.env` (see `.env.example`)
2. Full stack: `docker compose up -d --build`
3. Or local app: `docker compose up -d db` then `uv run python main.py migrate`
4. `docker compose run --rm -e DRY_RUN=true app python main.py --once` (or local equivalent)
5. With real Telegram credentials, confirm channel posts and no duplicates on second run
