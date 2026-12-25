# Epic 8 · Issue #9 task packet

Base: main at a3ff899, including PRs #22 and #23. No prerequisite issues.

## Objective and boundary

Compose publishes the demo database on every host interface. Backend tests
can also write to it through application defaults or the root .env file.
Limit host access to IPv4 loopback and require an explicit process setting
before collecting tests. This is a nonfunctional requirement under ADR 004.

- Bind db in docker-compose.yml to 127.0.0.1:55432, retaining container
  port 5432, credentials, database, and the existing incident_pgdata volume.
- In backend/tests/conftest.py, reject a missing or blank DATABASE_URL
  before test modules import the application. Never print its value.
- Update README setup and verification. Exercise both safeguards in CI
  using disposable resources and the existing job environment, without secrets.

No changes to accounts, application configuration, dependencies, schema,
migrations, API, UI or other issues. PostgreSQL remains authoritative.
FastAPI authorization, bound approvals, independent verification, versioned
atomic writes and unchanged history on failed transitions remain intact.

## Acceptance and rollback

Inspect the running Compose port and require only 127.0.0.1:55432.
Check that pytest fails clearly without an exported URL even with .env,
and that README Verify passes with a disposable PostgreSQL URL, including
migration and drift checks, API tests, Node 24 clean install, audit and build.
An explicitly supplied URL can still target the wrong database. Operators
must check it before migrations and tests. Revert the change and recreate
the container to roll back, retaining the volume. This restores the original
network exposure and test fallback risk.
