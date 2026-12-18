#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
export PATH="$HOME/.local/bin:/opt/homebrew/bin:$PATH"
if [ -f .env ]; then
    set -- --env-file .env
else
    set --
fi
exec uv run --project data_extraction_workflow --locked --extra telegram "$@" python demo/france_sync.py
