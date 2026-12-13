#!/bin/sh
# Start QuantForge on Render. Data lives on the persistent disk (DATA_DIR);
# each data folder in /app is a link into it, so restarts and deploys keep it.
set -eu
DATA_DIR="${DATA_DIR:-/data}"
cd /app

for d in market_data paper_accounts research_library backtest_results \
         auth_data prices_data logs agent_chat agent_notes agent_spend research_log \
         backtest_contracts backtest_experiments backtest_rankings outputs workspaces docs/reviews; do
  mkdir -p "$DATA_DIR/$d"
  if [ -d "$d" ] && [ ! -L "$d" ]; then
    # Files baked into the image (research_log) seed an empty disk folder.
    cp -Rn "$d"/. "$DATA_DIR/$d"/ 2>/dev/null || true
    rm -rf "$d"
  fi
  [ -L "$d" ] || ln -s "$DATA_DIR/$d" "$d"
done
chmod 700 "$DATA_DIR/auth_data" "$DATA_DIR/prices_data"

if [ -z "${QUANTFORGE_PUBLIC_HOST:-}" ] && [ -n "${RENDER_EXTERNAL_HOSTNAME:-}" ]; then
  export QUANTFORGE_PUBLIC_HOST="$RENDER_EXTERNAL_HOSTNAME"
fi
: "${QUANTFORGE_PUBLIC_HOST:?set QUANTFORGE_PUBLIC_HOST (the public host name, no https://)}"

alembic upgrade head
exec quantforge serve
