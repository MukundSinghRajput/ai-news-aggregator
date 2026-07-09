# AI News Aggregator — uv-native slim image (Python 3.13)
FROM ghcr.io/astral-sh/uv:python3.13-bookworm-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

WORKDIR /app

# Dependency layer (cached until lock/pyproject change).
# build-essential only for any source builds, then stripped for a smaller image.
COPY pyproject.toml uv.lock ./
RUN apt-get update \
    && apt-get install --yes --no-install-recommends build-essential \
    && uv sync --frozen --no-dev --no-install-project \
    && apt-get purge --yes --auto-remove build-essential \
    && rm -rf /var/lib/apt/lists/*

# Application code (+ README for package metadata)
COPY app ./app
COPY main.py profile.json README.md docker-entrypoint.sh ./
RUN chmod +x docker-entrypoint.sh \
    && uv sync --frozen --no-dev

RUN useradd --create-home --uid 10001 appuser \
    && chown -R appuser:appuser /app
USER appuser

ENTRYPOINT ["./docker-entrypoint.sh"]
CMD ["uv", "run", "--no-sync", "python", "main.py"]
