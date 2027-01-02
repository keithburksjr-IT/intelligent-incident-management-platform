#!/bin/bash
# Setup script for a Claude Code cloud environment (Ubuntu 24.04, run as root).
# Do not run it on your own computer. Paste it into the environment's
# "Setup script" box at claude.ai/code, or choose this file there.
#
# It installs Python 3.14 and a command named `incident-env`. Only files are
# kept between cloud sessions, so incident-env starts PostgreSQL when needed:
#
#   incident-env scripts/verify.sh all
#
# The database is disposable and local to the session. Add no secrets here.
set -euo pipefail

fail() { echo "cloud-setup: $*" >&2; exit 1; }

[ "$(uname -s)" = Linux ] && [ "$(id -u)" = 0 ] ||
  fail "this is for a Claude Code cloud environment, not a local computer"
command -v uv >/dev/null || fail "uv is missing"
command -v psql >/dev/null || fail "PostgreSQL is missing"
[ -x /opt/node24/bin/node ] || fail "Node 24 is missing from /opt/node24"

# Use a current uv: an old one may only know prereleases of Python 3.14.
uv venv --quiet --clear /opt/incident-uv
uv pip install --quiet --python /opt/incident-uv/bin/python 'uv>=0.9'

# Download Python from GitHub, which the default network access allows.
export UV_PYTHON_INSTALL_DIR=/opt/incident-python
export UV_PYTHON_INSTALL_MIRROR=https://github.com/astral-sh/python-build-standalone/releases/download
/opt/incident-uv/bin/uv python install 3.14
/opt/incident-uv/bin/uv venv --quiet --clear --managed-python --python 3.14 /opt/incident-venv
/opt/incident-venv/bin/python -c \
  'import sys; sys.exit(sys.version_info[:2] != (3, 14) or sys.version_info.releaselevel != "final")' ||
  fail "expected a final release of Python 3.14"

cat > /usr/local/bin/incident-env <<'WRAPPER'
#!/bin/bash
# Run a command with this project's Python, Node and disposable database.
# Usage, from anywhere in the repository: incident-env <command> [arguments]
set -euo pipefail

fail() { echo "incident-env: $*" >&2; exit 2; }
as_root() { if [ "$(id -u)" = 0 ]; then "$@"; else sudo "$@"; fi; }
as_postgres() { (cd / && as_root runuser -u postgres -- "$@"); }

[ $# -gt 0 ] || fail "usage: incident-env <command> [arguments]"
root="$(git rev-parse --show-toplevel)" || fail "run this inside the repository"
[ -f "$root/backend/requirements.txt" ] || fail "no backend/requirements.txt in $root"

if ! pg_isready -q -h 127.0.0.1 -p 5432; then
  as_root service postgresql start >&2
  for _ in $(seq 30); do
    pg_isready -q -h 127.0.0.1 -p 5432 && break
    sleep 1
  done
  pg_isready -q -h 127.0.0.1 -p 5432 || fail "PostgreSQL did not start on port 5432"
fi

# These throwaway credentials only work inside this session.
if [ "$(as_postgres psql -tAc "SELECT 1 FROM pg_roles WHERE rolname = 'incident_test'")" != 1 ]; then
  as_postgres psql -qc "CREATE ROLE incident_test LOGIN PASSWORD 'incident_test'"
  as_postgres psql -qc "ALTER ROLE incident_test SET timezone = 'UTC'"
fi
if [ "$(as_postgres psql -tAc "SELECT 1 FROM pg_database WHERE datname = 'incidents_test'")" != 1 ]; then
  as_postgres createdb -O incident_test -T template0 -E UTF8 --locale=C.UTF-8 incidents_test
fi

# Match the checked-out branch. This is quick when nothing changed.
/opt/incident-uv/bin/uv pip install --quiet --python /opt/incident-venv/bin/python \
  -r "$root/backend/requirements.txt"

export DATABASE_URL='postgresql+psycopg://incident_test:incident_test@127.0.0.1:5432/incidents_test'
export VIRTUAL_ENV=/opt/incident-venv
export PATH="/opt/incident-venv/bin:/opt/node24/bin:$PATH"
exec "$@"
WRAPPER
chmod 755 /usr/local/bin/incident-env

# Tell Claude about this in every session that uses the environment.
notes="$HOME/.claude/CLAUDE.md"
mkdir -p "$HOME/.claude"
if ! grep -qs 'incident-env' "$notes"; then
  cat >> "$notes" <<'NOTES'
# Incident platform cloud environment

- Read `AGENTS.md` in the repository root before starting work and follow it.
- Run project commands through `incident-env`, for example
  `incident-env scripts/verify.sh all`. It supplies Python 3.14, Node 24 and a
  disposable PostgreSQL database through `DATABASE_URL`. Docker is not needed.
NOTES
fi

echo "cloud-setup: ready"
