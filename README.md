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
- `PUT /api/v1/incidents/{id}` replaces the editable title and description.
  Send both fields and the current `expected_version` with an analyst token.
  Use `"description": null` to clear the description.
- `PATCH /api/v1/incidents/{id}` changes the supplied title or description.
  It uses the same role and version checks. Both edit methods accept incidents
  in `NEW`, `ASSIGNED`, or `INVESTIGATING`.
- `DELETE /api/v1/incidents/{id}?expected_version=1` archives a `NEW` incident
  with an analyst token. It returns `204`. The record and its evidence stay in
  PostgreSQL, but incident reads and lifecycle writes no longer find it.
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
`AWAITING_APPROVAL` with its approval recorded. A rejection increments the version, returns the incident
to `INVESTIGATING`, and clears the active recommendation. The audit snapshot
preserves the rejected text. Resubmission generates a new recommendation ID.
This is the local policy for the rejection path and the period between approval
and execution, which the specification does not define.

Migration `0004` gives existing submitted recommendations an ID. Historical
review rows remain visible with no recommendation binding. The synthetic
approver credential is recorded as `local-approver`.

`POST /api/v1/incidents/{id}/start-remediation` moves an incident from
`AWAITING_APPROVAL` to `REMEDIATING`. Use the local approver token and send the
current `expected_version` (read it again after approval) and `recommendation_id`.
The incident must have an assigned team and a saved approval for that incident
whose recommendation ID and snapshot match the current submission. The state,
version, and lifecycle event are committed together. A stale, repeated, or
ineligible request returns `409` without writing history.

This local API only records the state change. Actual execution requires a
separate executor identity and independent checks of approval expiry, exact
action and target, and replay protection as defined in the specification.

## Synthetic recovery policy

The specification requires recovery verification before resolution and directs
failed recovery to rollback or escalation. It leaves the manual roles,
probe threshold, and inconclusive result handling open. This local demo uses
the following rules.

| Step | Recorder | Evidence | Resulting state |
| --- | --- | --- | --- |
| Remediation outcome | Approver | Synthetic outcome and a nonblank observation note | Success moves to `VERIFYING`. Failure moves to `ESCALATED` for human follow-up. |
| Recovery verification | Analyst | One to three synthetic HTTP status codes for the original failing endpoint, submitted after a successful outcome | Three 2xx responses resolve the incident. Any 5xx escalates it. Other results are inconclusive and leave it in `VERIFYING`. |

Send `expected_version`, the current approved `recommendation_id`, and a
fresh `report_id` UUID with each report. The API verifies the exact approved
recommendation and saves the report, version increment, and any lifecycle
transition in one transaction. For an inconclusive check, use the returned
version and a fresh report ID to submit more evidence. A reused report ID is a
conflict. `ESCALATED` calls for human review. This slice records synthetic
observations and leaves execution, automated retry or rollback, and
notifications for later work.

- `POST /api/v1/incidents/{id}/remediation-outcome` also takes `outcome`
  (`succeeded` or `failed`) and `note`.
- `POST /api/v1/incidents/{id}/verify-recovery` also takes `endpoint` and
  `status_codes`, for example `"POST /api/checkout"` and `[200, 201, 204]`.
- The incident response exposes the persisted reports as `recovery_evidence`.
  Migration `0006` creates the evidence table.

### Walk through recovery in Postman

In the manual workbench, create, assign, investigate, and submit an incident.
Approve its recommendation, refresh `manual_version`, then send **POST Record
start of remediation**. Keep the same `manual_recommendation_id` through the
recovery steps and copy the returned version after every successful write.

- **Recovery:** Send **POST Report remediation success**, then **POST Verify
  recovery passed**. Read the incident and check that it is `RESOLVED` with both
  reports in `recovery_evidence`.
- **Inconclusive or failed recovery:** Use a separate incident. After a
  successful outcome, send **POST Verify recovery inconclusive** to see it
  remain in `VERIFYING`. Then send **POST Verify recovery failed** with the
  updated version to see it reach `ESCALATED`. To escalate directly from
  `REMEDIATING`, use **POST Report remediation failure** on another incident.

The requests generate a report UUID on each send. To test a replay, copy the
previous report's UUID into the request body in place of `{{$guid}}` and use
the current version.

## Closure and postmortem policy (WF-04)

The specification requires resolution evidence and a postmortem before
`RESOLVED → CLOSED`. It leaves closure authority, required fields and the
effect of outstanding actions open. The local demo uses these rules.

- An analyst submits one final postmortem and closes a resolved incident
  in one transaction. Approvers retain their remediation decision role.
  All three roles can read the result. There is no draft or reopen step.
- Supply the current version and the passing verification report UUID.
  The server checks the matching approved recommendation, a preceding
  successful outcome and three 2xx observations for the affected endpoint.
  A status label alone cannot establish recovery.
- Provide a nonblank impact summary, root cause and resolution, plus at
  least one corrective action with an owner and status (`OPEN` or `DONE`).
  Open actions do not block closure because longer-term prevention may
  continue after service recovery. These are snapshots at closure.
  Updating tasks after closure is outside this demo.
- The final postmortem, actions, evidence reference, version increment
  and lifecycle event are saved together. A rejected request changes none
  of them. Closure does not archive the incident.

Migration `0007` adds `postmortems` and `postmortem_action_items`. Existing
incidents return `postmortem: null` until closed. A downgrade is blocked
once a postmortem exists.

### Close a synthetic incident in Postman

1. Refresh the Manual API workbench collection and follow the successful
   recovery path above. Copy the resolved incident's version into
   `manual_version` and the **passed** verification's `report_id` from
   `recovery_evidence` into `manual_verification_id`.
2. Send **POST Close denied (viewer)** (403) and **POST Close denied
   (incomplete)** (422). **GET Get incident by ID** should still show
   `RESOLVED`, unchanged history and a null `postmortem`.
3. Edit the synthetic fields in **POST Close incident** and send it.
   `POST /api/v1/incidents/{id}/close` takes `expected_version` and a
   `postmortem` containing `verification_report_id`, `impact`, `root_cause`,
   `resolution` and 1–20 `actions` with `action`, `owner` and `status`.
4. Expect 200 and `CLOSED`. Repeat the request (409), then read the
   incident again. Check for one closure event and the saved postmortem.

## Verify

With PostgreSQL running and dependencies installed:

```bash
cd backend && ../.venv/bin/pytest -q && cd ..
cd frontend && npm run build && cd ..
```

The review integration test checks PostgreSQL after denied submissions and
verifies that a fresh GET returns each accepted decision with its exact
recommendation snapshot.

### Postman Desktop

For manual entry, import the [manual API workbench](postman/incident-management-manual.postman_collection.json)
and select the same local environment. Open **POST Create incident**, edit
the JSON under **Body**, and click **Send**. Use **GET List incidents** or copy
the response's `id` and `version` into the workbench collection variables
`manual_incident_id` and `manual_version` to operate on that incident.
Refresh `manual_version` after each update. Use the named lifecycle POST
requests to assign, investigate, and submit for approval. Import
[Manual edits](postman/incident-management-edits.postman_collection.json) to try
PUT, PATCH, and DELETE on a synthetic incident. Copy its ID and current version
into that collection's `edit_incident_id` and `edit_version` variables. Set
`edit_base_url` to the server that holds that incident.

For an automated check, run the smoke-test collection as follows.

1. Start the local PostgreSQL and FastAPI services after applying migrations
   through revision `0005`. Use an isolated test database if you want to keep
   the synthetic incidents out of your demo history. The collection creates one
   incident per run, so it works against an empty migrated database without seeding.
2. In Postman Desktop, select **Import** and import the
   [API collection](postman/incident-management.postman_collection.json) and
   [local environment template](postman/local.postman_environment.json).
3. Select **Incident Management — Local**. Set the local values of
   `viewer_token`, `analyst_token`, and `approver_token` to the corresponding
   tokens configured for FastAPI. Keep these values local and use `base_url`
   to match the API address.
4. Open **Incident Management Platform — API smoke tests** and select
   **Run → Functional → Local**. Run the requests in order with one iteration.
   The runner carries the synthetic incident ID, recommendation ID, and version
   between requests.

The collection checks authentication, the analyst lifecycle, viewer denial,
stale and mismatched reviews, the saved recommendation snapshot, and duplicate
review protection. Use the API integration suite for rejection and concurrent
decision coverage.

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
