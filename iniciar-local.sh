#!/bin/sh
set -eu

cd "$(dirname "$0")"

if ! command -v python3 >/dev/null 2>&1; then
    echo "Python 3.10 ou superior é necessário." >&2
    exit 1
fi

if [ ! -x .venv/bin/python ]; then
    python3 -m venv .venv
fi

if ! .venv/bin/python -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then
    echo "O ambiente .venv precisa de Python 3.10 ou superior." >&2
    exit 1
fi

if ! .venv/bin/python -c 'import importlib.util, sys; modules = ("fastapi", "uvicorn", "pymongo", "psycopg", "dotenv", "argon2", "itsdangerous", "email_validator", "httpx", "PIL", "qdrant_client", "sentence_transformers"); sys.exit(any(importlib.util.find_spec(m) is None for m in modules))'; then
    echo "A instalar as dependências em falta no ambiente virtual..."
    .venv/bin/python -m pip install -r backend/requirements.txt
fi

exec .venv/bin/python local/iniciar.py
