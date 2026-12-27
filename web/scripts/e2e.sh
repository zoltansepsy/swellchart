#!/bin/sh
# `pnpm e2e`: builds the web app against the local Supabase and runs e2e/ with the API and that
# build. Needs `supabase start`. Arguments go to Playwright.
set -eu
cd "$(dirname "$0")/.."

status=$(cd .. && supabase status -o env 2>/dev/null) || status=''
value() {
  printf '%s\n' "$status" | sed -n "s/^$1=\"\(.*\)\"\$/\1/p"
}
if [ -z "$(value API_URL)" ] || [ -z "$(value DB_URL)" ]; then
  echo "The local Supabase stack is not running: run \`supabase start\` first." >&2
  exit 1
fi

# libpq reads these beside DATABASE_URL, and could send the connection elsewhere.
unset PGHOSTADDR PGSERVICE PGSERVICEFILE

export E2E_ENV=1
export E2E_API_PORT="${E2E_API_PORT:-8765}"
export E2E_WEB_PORT="${E2E_WEB_PORT:-4173}"

# Every setting of the backend is set here, the empty ones too: it also reads the repository's .env,
# and a developer's real keys must not reach the run.
export DATABASE_URL="$(value DB_URL)"
export SUPABASE_URL="$(value API_URL)"
export SUPABASE_JWT_ISSUER=''
export SUPABASE_JWT_SECRET="$(value JWT_SECRET)"
export SUPABASE_SERVICE_ROLE_KEY="$(value SERVICE_ROLE_KEY)"
export REQUIRE_MFA=true
# The load measurement serves the app over HTTPS (playwright.e2e.config.ts).
scheme=http
[ -z "${E2E_LIGHTHOUSE:-}" ] || scheme=https
export CORS_ORIGINS="[\"$scheme://127.0.0.1:$E2E_WEB_PORT\"]"
export DATABENTO_API_KEY=''
export ANTHROPIC_API_KEY=''
export TELEGRAM_BOT_TOKEN=''
export WEB_APP_URL=''
export HEALTHCHECK_PING_URL=''
export BINANCE_API_URL=''
export CALENDAR_CONTACT_EMAIL=''
export TREE_NEWS_ENABLED=''
export TREE_NEWS_API_KEY=''
export BYBIT_KEY_SEAL_PUBLIC_KEY=''
export BYBIT_KEY_SEAL_PRIVATE_KEY=''
export WORKER_OUTBOUND_IPS='[]'
export BACKTEST_WORKERS=1
export BACKTEST_CHUNK_MAX_RSS_MB=1536

export VITE_SUPABASE_URL="$SUPABASE_URL"
export VITE_SUPABASE_ANON_KEY="$(value ANON_KEY)"
export VITE_API_URL="http://127.0.0.1:$E2E_API_PORT"

seed() {
  (cd ../backend && uv run python -m tests.e2e_seed "$@")
}
trap 'seed cleanup >/dev/null || echo "Clean-up failed: run \`uv run python -m tests.e2e_seed cleanup\`" >&2' EXIT
# dash skips the EXIT trap when a signal ends it, so a signal must end the script by `exit`.
trap 'exit 130' INT
trap 'exit 143' TERM HUP

corepack pnpm exec vite build --outDir dist-e2e --logLevel warn
corepack pnpm exec playwright test -c playwright.e2e.config.ts "$@"
