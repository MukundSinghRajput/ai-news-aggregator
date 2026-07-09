#!/bin/sh
set -e

# Auto-migrate when starting the app (python main.py … or uv run … python main.py …).
# Skip when the user is only running migrate.
has_main=false
is_migrate=false
prev=
for arg in "$@"; do
  if [ "$arg" = "main.py" ]; then
    has_main=true
  fi
  if [ "$prev" = "main.py" ] && [ "$arg" = "migrate" ]; then
    is_migrate=true
  fi
  prev=$arg
done

if [ "$has_main" = true ] && [ "$is_migrate" = false ]; then
  echo "Running database migrations..."
  uv run --no-sync python main.py migrate
fi

exec "$@"
