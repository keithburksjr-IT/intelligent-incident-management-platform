# Intelligent Incident Management — First Slice

A local workflow for synthetic HTTP 500 incidents. An analyst assigns the incident, starts investigation, and submits a recommendation. An approver reviews the submitted recommendation and records a decision in PostgreSQL.

# Intelligent Incident Management

A local FastAPI and PostgreSQL demo for synthetic HTTP 5xx incidents. Classify
and route work, track response and resolution deadlines, review recommendations,
record synthetic recovery evidence and verify corrective actions. React covers
recommendation review. Use [Postman](#classification-routing-and-slas) for
the full workflow. No remediation runs against real systems.

## Architecture

See the [request flow and trust boundaries](docs/architecture.md),
[architecture decisions](docs/decisions.md) and
[specification reference](docs/specification.md) for coverage and future scope.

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

Compose publishes PostgreSQL only on IPv4 loopback. Run
`docker compose port db 5432` and expect `127.0.0.1:55432`. Rerun
`docker compose up -d --wait db` to apply the binding to an existing demo.
Compose reuses the named volume. Avoid `docker compose down -v`, which
deletes the data.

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

Generate six distinct tokens by running `openssl rand -hex 32` once per
account. Set the keys below in the root `.env` and restart FastAPI. For
Postman, use the equivalent lowercase key without `LOCAL_` (for example
`problem_coordinator_token`). Keep credentials local. Never export filled
environments or use real incident data.

| Server key | Synthetic identity | Responsibilities |
| --- | --- | --- |
| `LOCAL_VIEWER_TOKEN` | `local-viewer` | Read only |
| `LOCAL_ANALYST_TOKEN` | `local-analyst` | Investigate, verify recovery, submit postmortems, work assigned actions |
| `LOCAL_APPROVER_TOKEN` | `local-approver` | Review recommendations and report remediation |
| `LOCAL_INCIDENT_COMMANDER_TOKEN` | `local-incident-commander` | Resume escalated investigations and close incidents |
| `LOCAL_PROBLEM_COORDINATOR_TOKEN` | `local-coordinator` | Close incidents, manage actions and independently verify others' work |
| `LOCAL_SECOND_COORDINATOR_TOKEN` | `local-coordinator-2` | Same permissions, separate identity |

Tokens represent synthetic accounts. Each existing account has one role.
The server returns its authenticated actor and role list from `GET /api/local/me`
(`actor` and `roles`). The server uses that actor for stored workflow history.
Anyone holding a token can act as its configured account. Keep the two coordinator tokens separate when
demonstrating independent review.

Open <http://localhost:5173>. Enter a token and select **Check access** to load
the incident. All five roles can read incidents and audit history. To prepare a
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

## Classification, routing and SLAs

Run `alembic -c backend/alembic.ini upgrade head` (currently revision `0011`)
and refresh the
[manual Postman workbench](postman/incident-management-manual.postman_collection.json).
Use the same [local accounts](#local-access). See the
[policy matrix and clock rules](docs/routing.md) and
[policy implementation](backend/app/policy.py).

1. Send **GET Routing policy** to see the supported categories, indicators,
   team mappings, impact/urgency matrix and SLA targets in minutes.
2. Send **POST Create and route — AI Security**. The analyst provides a
   classification alongside the synthetic HTTP event. The server returns
   `201`, `ASSIGNED`, version 2, Cyber/SOC and P1. Inspect `routing.reason`,
   `routing.policy_version`, `routing.response` and `routing.resolution`.
   Save `id` and `version` as `manual_incident_id` and `manual_version`.
3. Send **POST Start investigation** directly. A separate assignment is
   unnecessary. Check that the response completion time is set. Resolution
   still requires approval, a successful outcome and passing verification.
4. Try the Application, Cybersecurity and Security override examples.
   The override keeps the original Application classification and routes
   to Cyber/SOC. Free text alone never changes routing.

### Demonstrate an overdue incident

In a disposable database, run the [seed command](#local-setup). The seed uses
a fixed historical creation time of December 7, 2026 at 15:30 UTC. After that
timestamp plus four hours, both P1 deadlines will have passed. Use a NEW
seeded incident and copy its ID and current version into the manual variables.

1. **POST Route denied (viewer)** returns 403. **POST Classify and route NEW
   incident** uses the analyst token and returns the calculated deadlines.
   A second attempt returns 409. The original clock never resets.
2. **POST Check incident SLA** returns one record per missed target. Repeat
   for an empty list. **POST Sweep all SLAs** checks every routed incident
   in the selected database and can record other missed targets.
3. **GET List SLA escalations** reads the persistent queue as Incident
   Commander. **GET Get incident by ID** includes the same records under
   `routing.escalations`. The incident remains assigned to Cyber/SOC.

### Routing API

- `GET /api/v1/routing-policy` returns the current versioned rules.
- `POST /api/v1/incidents` optionally accepts a `classification` object.
  Without it the existing NEW/manual workflow remains available.
- `POST /api/v1/incidents/{id}/route` accepts the following body for a NEW incident.

```json
{
  "expected_version": 1,
  "classification": {
    "service": "Checkout",
    "category": "Application",
    "subcategory": "HTTP 5xx",
    "impact": "low",
    "urgency": "low",
    "security_indicator": "Unauthorized agent activity"
  }
}
```

- `POST /api/v1/sla/check` runs an analyst-initiated sweep. Supply the
  optional `incident_id` query parameter for a single incident. Only newly
  recorded escalations are returned. Reads never create escalations.
- `GET /api/v1/sla/escalations?limit=50&offset=0` lists recorded escalations.
  All local roles may read them. No external messages are sent.

Migration `0010` preserves old incidents and histories with `routing: null`.
It blocks downgrade after a routing decision exists. Avoid editing existing
decisions to change policy. Update the policy version for future assignments.

## Incident API

- `POST /api/v1/incidents` accepts `title`, `request_id`, `endpoint`, `status_code` (500–599), and a timezone-aware `observed_at`. It returns `201` or `409` if the request ID already exists.
  The observed time must normalize to UTC between 1970-01-01 00:00:00 UTC
  and server UTC now plus five minutes, inclusive.
- `GET /api/v1/incidents?limit=20&offset=0` returns incidents newest first.
  All three paginated APIs (incidents, corrective actions, SLA escalations)
  require offsets between 0 and 2,147,483,647 inclusive; corrective action
  path IDs must be between 1 and 2,147,483,647 inclusive.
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

All HTTP request bodies are limited to 1 MiB (1,048,576 bytes), counted
as received, including chunked bodies. Larger bodies return `413`. Malformed
JSON, null characters (U+0000), lone Unicode surrogates, invalid dates and
out-of-range inputs return `422` without reflecting the submitted payload.
Other valid Unicode text is supported. Rejected writes do not change data
or history. New corrective-action assignments and creations require
`due_date` on or after the current UTC calendar date; existing overdue work
remains readable and can continue through its lifecycle.

Historical evidence is not rewritten. An older timestamp that PostgreSQL
can store but Python cannot represent may still prevent incident reads.
Before applying any separately approved remediation, identify such evidence
with this read-only query (the timestamp is returned as text rather than
decoded as a Python datetime):

```sql
SELECT incident_id, id AS evidence_id, observed_at::text AS stored_observed_at
FROM evidence
WHERE observed_at < TIMESTAMPTZ '0001-01-01 00:00:00+00'
   OR observed_at > TIMESTAMPTZ '9999-12-31 23:59:59.999999+00'
ORDER BY incident_id, id;
```

Run with the PostgreSQL session timezone set to UTC. Report any returned
rows for owner review; do not delete, clamp or silently repair them.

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
summary and runbook excerpt with the audit event, including the authenticated
reviewer and recommendation author. Stale versions, wrong states, mismatched
recommendation IDs and duplicate decisions return `409` before the self-review
check. An author cannot approve or reject their own recommendation (`403`).

An approval increments the incident version and keeps the incident in
`AWAITING_APPROVAL` with its approval recorded. A rejection increments the version, returns the incident
to `INVESTIGATING`, and clears the active recommendation, ID and author. The audit snapshot
preserves the rejected text and author. Resubmission generates a new recommendation ID.
This is the local policy for the rejection path and the period between approval
and execution, which the specification does not define.

Migration `0004` gives existing submitted recommendations an ID. Historical
review rows remain visible with no recommendation binding. Migration `0011`
adds nullable `recommendation_author` columns to `incidents` and `audit_events`,
which the incident and review responses expose. Existing authors stay unknown. A pending unknown-author submission
can be rejected, but cannot be approved (`409`) until an analyst resubmits it.
Previously recorded bound approvals with unknown authors remain usable. See
[ADR 006](docs/decisions.md#adr-006--bind-recommendations-and-decisions-to-authenticated-actors)
for the migration and rollback limits. Stop older API processes before upgrading
to 0011, and deploy the compatible API and React build together. Once author
history exists, recover from deployment failures by rolling forward. Older
code cannot reject a known-author recommendation on schema 0011.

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

### Resume an escalated investigation

Only an Incident Commander can call `POST /api/v1/incidents/{id}/resume`.
Send `expected_version` and a nonblank `reason` (up to 2,000 characters
after trimming). The incident returns to `INVESTIGATING` with its team,
SLA deadlines and prior evidence intact. All readers can see the actor
and `resume_reason` in `lifecycle_events`. Other events return a null reason.

The active submission, ID and author are cleared. The demo suggestion may
still appear in `recommendation`. An analyst must submit again and an
independent approver must approve the new ID, even for identical text.
Migration `0012` blocks downgrade after a resume has been recorded.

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

- **Resume:** Send **POST Resume investigation** on the escalated incident.
  Copy the returned version and check the latest event reason. Submit again,
  replace `manual_recommendation_id` with the new ID and refresh the version.
  Starting remediation must return 409 until approval. Approve, refresh the
  version, start remediation and follow the successful recovery path.

The recovery report requests generate a report UUID on each send. To test a replay, copy the
previous report's UUID into the request body in place of `{{$guid}}` and use
the current version.

## Closure and postmortem policy (WF-04)

The spec requires resolution evidence and a postmortem. The following local
policy defines who can close incidents and verify the resulting work.

1. An analyst submits `POST /api/v1/incidents/{id}/postmortem` with
   `expected_version` and a `postmortem` containing `verification_report_id`,
   `impact`, `root_cause`, `resolution` and 1–20 `actions`. Each action needs
   a description (`action`), a named analyst or coordinator `owner` from
   the table above and a `due_date` (YYYY-MM-DD). The server creates the
   immutable snapshot, individual OPEN records and initial events together.
   The incident stays RESOLVED and its version increases by one.
2. An Incident Commander or Problem Coordinator reviews the record and
   posts only `expected_version` to `/api/v1/incidents/{id}/close`.
   Submission and closure both require RESOLVED, a matching approval,
   successful remediation and the passing report for the affected endpoint
   with three 2xx observations. Closure saves the authenticated actor,
   transition and incident version together. Open work does not block closure.

### Independent corrective actions

The postmortem preserves the original assignment and status. Use the action ID
from `postmortem.actions` to read live work from
`GET /api/v1/corrective-actions/{id}`. The collection supports `incident_id`,
`status`, `limit` and `offset`. All accounts can read both. Action changes
never alter the incident version, snapshot or lifecycle history.

Each POST below uses `/api/v1/corrective-actions/{id}` plus the suffix shown.
Send the current **action** version as `expected_version`. Every accepted
request increments that version and appends one timestamped event.

| Suffix | Permission and additional fields | Result |
| --- | --- | --- |
| `/assign` | Problem Coordinator supplies `owner` and `due_date` while OPEN | OPEN with updated assignment |
| `/start` | Assigned owner only | OPEN → IN_PROGRESS |
| `/submit` | Assigned owner supplies nonblank `evidence` | IN_PROGRESS → PENDING_VERIFICATION |
| `/verify` | Independent Problem Coordinator supplies `decision` and nonblank `note` | `accepted` → CLOSED or `rejected` → IN_PROGRESS |

An owner or submitter cannot accept or reject their own evidence. Assignment
locks when work starts. After rejection, previous evidence stays in history
and the owner must resubmit. Acceptance records `verified_by` and `verified_at`.

Migration `0008` preserves `0007` snapshots including historical DONE labels.
Without independent proof, imported work starts OPEN with the old label in
its first event. A coordinator must assign a named owner and due date before
work starts. Downgrade is blocked once new action history exists.

### Manual Postman walkthrough

Refresh the Manual API workbench and add the three new token keys from the
local environment template. Update `manual_version` after each incident write.

1. Follow the successful recovery path above. Copy the passed verification's
   `report_id` to `manual_verification_id`. Try **Close denied (missing
   postmortem)** (409), then **Submit postmortem** as the analyst.
2. Copy the first action ID to `manual_action_id`. Try **Close denied
   (analyst)** (403), then **Close incident** or its coordinator alternative.
3. **List corrective actions** and **Get corrective action**. Copy the live
   version into `manual_action_version` after every action write, including
   optional reassignment. The first sample action belongs to `local-coordinator`.
4. **Start corrective action**, then **Submit completion evidence**.
   Both **Verify denied** requests return 403. **Reject completion** as
   the second coordinator, edit the evidence and submit it again.
5. **Accept completion** as the second coordinator. A repeat returns 409.
   Read the action for both attempts and the incident for the unchanged
   snapshot. The second action remains OPEN.

## Verify

Use a disposable PostgreSQL database with a role that can create schemas.
Activate the Python environment and use Node 24. In a separate shell,
export `DATABASE_URL` for that disposable database before running **any**
commands below. For example, if you have created `incidents_test` on a
separate local server with socket authentication, use
`export DATABASE_URL='postgresql+psycopg:///incidents_test'`.

Pytest refuses a missing or blank environment variable even if the root
`.env` supplies a URL. It cannot tell whether an explicit URL is safe.
Check the target yourself. Tests write data, and Alembic still uses demo
settings if the variable is absent. From the repository root run

```bash
python -m alembic -c backend/alembic.ini upgrade head
python -m alembic -c backend/alembic.ini check
(cd backend && python -m pytest -q)
(cd frontend && npm ci && npm audit --audit-level=high && npm run build)
```

`scripts/verify.sh [all|backend|frontend]` runs the same checks. It stops if
`DATABASE_URL` is missing or uses the demo port 55432.

Migration `0009` validates historical workflow values. It stops on unknown
values and leaves the existing data intact. See [ADR 003](docs/decisions.md)
for rollback and investigation guidance. Migration tests exercise historical
snapshots and failed upgrades inside separate temporary schemas.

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

1. Start local PostgreSQL, apply migrations with
   `alembic -c backend/alembic.ini upgrade head` (currently revision `0011`),
   then start FastAPI. Use an isolated test database if you want to keep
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
the empty database, checks for schema drift and runs pytest. The frontend
job installs dependencies from the lockfile with `npm ci`, runs `npm audit`
with a high-severity failure threshold and builds React. CI uses Python 3.14
and Node 24, and requires no repository secrets.

## Intentionally deferred

Live simulator ingestion, LLM recommendations, MCP, remediation execution,
Azure deployment, and Microsoft Entra ID integration remain deferred.
