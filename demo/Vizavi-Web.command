#!/bin/sh
set -eu
cd "$(dirname "$0")"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:$PATH"
if [ -x ../.venv/bin/python ]; then
    exec ../.venv/bin/python web.py
fi
if [ -L runtime/web-python ] && [ -x runtime/web-python ]; then
    python_path=$(readlink runtime/web-python)
    exec "$python_path" web.py
fi
exec uv run --no-project --python 3.12 --with 'fastapi>=0.115,<1' --with 'uvicorn>=0.30,<1' web.py
