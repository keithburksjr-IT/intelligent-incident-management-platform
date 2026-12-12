# Intelligent Incident Management — First Slice

A deliberately small local workflow: seed one synthetic HTTP 500 incident, review its evidence and fixed runbook-based recommendation, then record an approval or rejection in PostgreSQL. Approval is an audit decision only; it does not execute remediation.

## Architecture

```text
React screen ──GET latest / POST review──> FastAPI ──SQLAlchemy──> PostgreSQL
                                                       │
python -m app.seed ────────────────────────────────────┘
```

- `incidents` stores the incident header.
- `evidence` stores the synthetic event (`request_id`, endpoint, status code, timestamp).
- `audit_events` is append-only review history (`decision`, note, timestamp).
- The recommendation and short runbook excerpt are fixed application content for this milestone.

## Local setup

Prerequisites: Docker, Python 3.11+, and Node 24 (the version used in CI).

```bash
cp .env.example .env
docker compose up -d --wait db
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
cd frontend && npm install && cd ..
```

PostgreSQL is exposed on host port `55432` to avoid collisions with an existing local PostgreSQL installation.

For an empty database, apply the migrations from the repository root before seeding or starting the API.

```bash
alembic -c backend/alembic.ini upgrade head
```

If the database was created by the original demo, back it up and verify that its schema matches revision `0001` before running `alembic -c backend/alembic.ini stamp 0001`. Stamping records the revision and preserves existing rows. If the schema differs, resolve the discrepancy before stamping. After adoption, use `upgrade head` for future revisions.

## Seed synthetic data

From the repository root, with the virtual environment active:

```bash
cd backend
python -m app.seed
cd ..
```

The command is repeatable: its stable request ID prevents duplicate seed incidents.

## Run the demo

Terminal 1:

```bash
source .venv/bin/activate
cd backend
uvicorn app.main:app --reload --port 8000
```

Terminal 2:

```bash
cd frontend
npm run dev
```

### Local access

Generate three distinct tokens with `openssl rand -hex 32` (run it three times). Set
`LOCAL_VIEWER_TOKEN`, `LOCAL_ANALYST_TOKEN`, and `LOCAL_APPROVER_TOKEN` in the root `.env`, then restart
FastAPI. Keep the tokens in the server environment and use them only for this
loopback demo.

Open <http://localhost:5173>. Enter a token and select **Check access** to load
the incident. All three roles can read incidents and audit history. An analyst
can create incidents through the API. An approver can record a decision with a
note. After a reload, enter a token again to see the saved audit history.

Send `Authorization: Bearer <token>` with incident API requests. FastAPI
returns `401` for a missing, invalid, or ambiguously configured token and `403`
when a valid role lacks permission. In the interactive API docs, use
**Authorize** to enter the token for the role you want to test.

API docs are at <http://localhost:8000/docs>. To stop the database, run `docker compose down`. Data remains in the named Docker volume; `docker compose down -v` intentionally removes it.

## Incident API

- `POST /api/v1/incidents` accepts `title`, `request_id`, `endpoint`, `status_code` (500–599), and a timezone-aware `observed_at`. It returns `201` or `409` if the request ID already exists.
- `GET /api/v1/incidents?limit=20&offset=0` returns incidents newest first.
- `GET /api/v1/incidents/{id}` returns one incident or `404`.
- `POST /api/v1/incidents/{id}/assign` moves a `NEW` incident to `ASSIGNED`.
  Send an analyst token and a body such as
  `{"team":"Checkout Support","expected_version":1}`, using the version from
  the incident response. A stale version or an incident outside `NEW` returns
  `409`. The response includes the new version, assigned team, and timestamped
  lifecycle event. The synthetic analyst credential is recorded as `local-analyst`.
- `POST /api/v1/incidents/{id}/investigate` moves an `ASSIGNED` incident to
  `INVESTIGATING`. Send an analyst token and `{"expected_version":2}` for an
  incident at version 2. The transition preserves the assigned team and adds
  a lifecycle event. A stale version or an incident outside `ASSIGNED` returns
  `409`.

Migration `0002` converts existing `open` incidents to `NEW` and keeps their
evidence and review history. Run `alembic -c backend/alembic.ini upgrade head`
before starting the updated API.

The review screen continues to show the newest incident, including one created through the API.

## Verify

With PostgreSQL running and dependencies installed:

```bash
cd backend && ../.venv/bin/pytest -q && cd ..
cd frontend && npm run build && cd ..
```

The review integration test checks PostgreSQL after a denied viewer submission,
then verifies that an approver's rejection is the sole audit event returned by a
fresh GET.

## Workflow to explain

1. React loads `GET /api/incidents/latest` after checking the local access token.
2. FastAPI joins the incident to its evidence and audit events, adds the fixed recommendation, and returns one response model.
3. The reviewer submits `POST /api/incidents/{id}/reviews` with `decision` and `note`.
4. FastAPI validates the decision, inserts an `audit_events` row, commits it, and returns the saved event with its database timestamp.
5. React reloads the incident. After a browser refresh, checking access repeats the GET and shows the PostgreSQL-backed decision.

## Continuous integration

GitHub Actions runs two independent jobs on pushes and pull requests. The API
job starts a disposable PostgreSQL 16 service, applies Alembic migrations to
the empty database, and runs pytest. The frontend job installs dependencies
from the lockfile with `npm ci` and builds React. The workflow uses Python 3.14
and Node 24, and requires no repository secrets.

## Intentionally deferred

Live simulator ingestion, LLM recommendations, MCP, remediation execution,
Azure deployment, and Microsoft Entra ID integration remain deferred.
