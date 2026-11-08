#!/bin/sh
# Share ZORA from this Mac through a Cloudflare quick tunnel.
#
# Usage (from backend/):  sh scripts/share.sh
#
# Starts the app with HTTPS-only cookies and Cloudflare's visitor address
# trusted, keeps the Mac awake, and opens a tunnel. The public address
# (https://....trycloudflare.com) is printed below and changes on every run.
# Press Ctrl+C to stop everything. Needs PostgreSQL and Ollama running.
#
# While this runs, open the app through the tunnel address: the cookie is
# HTTPS-only, so plain http://127.0.0.1 sign-in may not work in every browser.

set -eu
cd "$(dirname "$0")/.."
PORT="${PORT:-8000}"

if lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
  echo "Port $PORT is already in use. Stop the other server first (Ctrl+C in its window)." >&2
  exit 1
fi

COOKIE_SECURE=true TRUST_CLOUDFLARE_HEADER=true \
  .venv/bin/uvicorn app.web.main:app --host 127.0.0.1 --port "$PORT" &
APP=$!
# Keep the Mac awake (no idle or system sleep) while sharing.
caffeinate -i -s -w "$APP" &
trap 'kill "$APP" 2>/dev/null; kill "$TUNNEL" 2>/dev/null; exit 0' INT TERM

sleep 3
cloudflared tunnel --no-autoupdate --url "http://127.0.0.1:$PORT" &
TUNNEL=$!
wait "$APP"
