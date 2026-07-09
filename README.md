# AI News Aggregator

Fetches the latest AI news from **OpenAI**, **Claude**, and **Grok/xAI** blogs plus **YouTube** (with transcripts), stores them in **PostgreSQL**, and posts to your **Telegram** channel using Bot API **rich messages** (`sendRichMessage`).

## Features

- RSS scrapers for OpenAI / Claude / Grok (HTML fallback where needed)
- YouTube channel feeds + `youtube-transcript-api`
- PostgreSQL + SQLAlchemy with dedupe by `(source, external_id)`
- User **profile** (keywords / sources) to filter what gets posted
- Telegram **Rich Markdown** posts
- CLI with scrape **interval**: `python main.py` (default **6 hours** via `.env`)

## Project layout

```
app/
  agent/       # Telegram client + summarizer
  database/    # SQLAlchemy models & repository
  process/     # pipeline, filters, formatter
  profile/     # interests / user profile
  scrapers/    # OpenAI, Claude, Grok, YouTube
  cron/        # interval scheduler
main.py
```

## Setup

### Environment

```bash
cp .env.example .env
# edit TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, optional YOUTUBE_CHANNEL_IDS / LLM_*
```

Create a bot with [@BotFather](https://t.me/BotFather), add it as **admin** of your channel, and set `TELEGRAM_CHAT_ID` to `@channelusername` or the numeric `-100…` id.

Optionally edit `profile.json` (keywords / sources). Empty `keywords` means “post everything from allowed sources”.

---

### Option A — Full stack with Docker (recommended)

Runs **Postgres + the app** (scheduler). Migrations run automatically on app start. Compose overrides `DATABASE_URL` so the app talks to the `db` service.

```bash
# Build and start db + app (scheduler loop)
docker compose up -d --build

# Logs
docker compose logs -f app

# One-shot scrape + publish (uses same image / env)
docker compose run --rm app uv run --no-sync python main.py --once

# Dry run (no Telegram; still writes DB)
docker compose run --rm -e DRY_RUN=true app uv run --no-sync python main.py --once

# Migrate only
docker compose run --rm app uv run --no-sync python main.py migrate

# Stop
docker compose down
```

---

### Option B — Local app + Docker Postgres only

```bash
# Postgres only
docker compose up -d db

uv sync
# or: pip install -e .

uv run python main.py migrate
uv run python main.py --once          # one cycle
uv run python main.py                 # loop (SCRAPE_INTERVAL_MINUTES)
uv run python main.py --interval 360  # override minutes
DRY_RUN=true uv run python main.py --once
```

Use `DATABASE_URL=...@localhost:5432/...` in `.env` for this mode.

## CLI

| Command | Description |
|---------|-------------|
| `python main.py migrate` | Create tables |
| `python main.py --once` | Single pipeline cycle |
| `python main.py` | Loop using `SCRAPE_INTERVAL_MINUTES` (default 6h) |
| `python main.py --interval N` | Loop every N minutes |
| `-v` / `--verbose` | Debug logs |

## Configuration

See `.env.example`. Important variables:

| Variable | Purpose |
|----------|---------|
| `DATABASE_URL` | SQLAlchemy Postgres URL |
| `TELEGRAM_BOT_TOKEN` | Bot token |
| `TELEGRAM_CHAT_ID` | Channel id / @username |
| `YOUTUBE_CHANNEL_IDS` | Comma-separated channel IDs |
| `SCRAPE_INTERVAL_MINUTES` | Loop gap (default `360` = 6 hours) |
| `CLAUDE_RSS_URLS` | Comma-separated Anthropic/Claude RSS feeds |
| `OPENAI_RSS_URL` / `GROK_RSS_URL` | Blog feed URLs |
| `PROFILE_PATH` | Path to profile JSON |
| `DRY_RUN` | Skip real Telegram sends |
| `LLM_API_KEY` | Optional better summaries |

## Pipeline (incremental)

1. Load known IDs per source from Postgres (blog guid / YouTube `video_id`)
2. Per source feed walk:
   - **Empty DB for that source** → take only the **latest** item (not the whole feed)
   - **History exists** → walk newest→oldest and collect until a **known id** appears, then stop  
     (so 4 blogs/videos posted together are all picked up)
3. **YouTube only:** title + `video_id` → AI/heuristic gate (news only; drop tutorials/challenges)
4. If nothing to post → exit early
5. AI digest (YouTube includes `video_id`) → `sendRichMessage` + **Source 🔗** button
6. Mark `published` / `failed` / `skipped`

## License

MIT
