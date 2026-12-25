#!/usr/bin/env bash
# Local verification, as described under "Verify" in README.md.
# Usage: scripts/verify.sh [all|backend|frontend]
set -euo pipefail

fail() { echo "verify: $*" >&2; exit 2; }

target="${1:-all}"
case "$target" in
  all|backend|frontend) ;;
  *) fail "usage: scripts/verify.sh [all|backend|frontend]" ;;
esac

cd "$(dirname "$0")/.."
python="${PYTHON:-python}"

# Check every requirement before running anything.
if [ "$target" != frontend ]; then
  url="${DATABASE_URL:-}"
  [ -n "${url//[[:space:]]/}" ] ||
    fail "export DATABASE_URL for a disposable PostgreSQL database first"
  # Never print the URL: it can hold a password.
  case "$url" in
    *:55432*) fail "DATABASE_URL uses the demo database port 55432; use a disposable database" ;;
  esac
  "$python" -c 'import alembic, pytest' 2>/dev/null ||
    fail "activate the project's Python environment (or set PYTHON)"
fi
if [ "$target" != backend ]; then
  case "$(node --version 2>/dev/null)" in
    v24.*) ;;
    *) fail "the frontend needs Node 24 on PATH" ;;
  esac
fi

if [ "$target" != frontend ]; then
  "$python" -m alembic -c backend/alembic.ini upgrade head
  "$python" -m alembic -c backend/alembic.ini check
  (cd backend && "$python" -m pytest -q)
fi
if [ "$target" != backend ]; then
  (cd frontend && npm ci && npm audit --audit-level=high && npm run build)
fi

echo "verify: $target passed"
