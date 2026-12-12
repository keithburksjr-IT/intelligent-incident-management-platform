# Intelligent Incident Management — First Slice

A local workflow for synthetic HTTP 500 incidents. An analyst assigns the incident, starts investigation, and submits a recommendation. An approver reviews the submitted recommendation and records a decision in PostgreSQL.

## Architecture

```text
React screen ──GET latest / POST review──> FastAPI ──SQLAlchemy──> PostgreSQL
                                                       │
python -m app.seed ────────────────────────────────────┘
```

- `incidents` stores the incident header.
- `evidence` stores the synthetic event (`request_id`, endpoint, status code, timestamp).
- `audit_events` is append-only review history (`decision`, note, timestamp).
- The review screen displays fixed triage guidance until an analyst submits a recommendation.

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
the incident. All three roles can read incidents and audit history. To prepare a
recommendation for review, use the analyst token in the interactive API docs.
Get the seeded incident, then call `assign`, `investigate`, and
`submit-for-approval`, using the version returned by each preceding request.
Sign in to React with the approver token to record a decision. After a reload,
enter a token again to see the saved audit history.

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

`POST /api/v1/incidents/{id}/submit-for-approval` requires an analyst token,
the current `expected_version`, and a `recommendation` object with a nonblank
`summary` and `runbook_excerpt`. It moves an `INVESTIGATING` incident to
`AWAITING_APPROVAL` and saves the recommendation and lifecycle event together.
Missing or invalid data returns `422`. A stale version or wrong state returns
`409`. Migration `0003` adds storage for the submitted recommendation, which
the incident response and existing review screen display once available.

The review screen continues to show the newest incident, including one created through the API.

`POST /api/incidents/{id}/reviews` requires the approver role and a body with
`decision`, `recommendation_id`, `expected_version`, and an optional `note`.
Use the recommendation ID and incident version from the incident response.
The server records one decision per submission and saves the exact reviewed
summary and runbook excerpt with the audit event. Stale versions, mismatched
recommendation IDs, and duplicate decisions return `409` without writing history.

An approval increments the incident version and keeps the incident in
`AWAITING_APPROVAL` with its approval recorded. Starting remediation is a
separate transition. A rejection increments the version, returns the incident
to `INVESTIGATING`, and clears the active recommendation. The audit snapshot
preserves the rejected text. Resubmission generates a new recommendation ID.
This is the local policy for the rejection path and the period between approval
and execution, which the specification does not define.

Migration `0004` gives existing submitted recommendations an ID. Historical
review rows remain visible with no recommendation binding. The synthetic
approver credential is recorded as `local-approver`.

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
2. FastAPI returns the incident, its current recommendation ID and content, and its evidence and history.
3. The reviewer submits a decision with the displayed recommendation ID and version.
4. FastAPI verifies the recommendation under an incident row lock and commits the decision and any state change together.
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
