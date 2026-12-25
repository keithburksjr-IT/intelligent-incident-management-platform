---
name: verify
description: Verify changes to the incident platform (migrations, schema drift, API tests, frontend audit and build). Use before committing, handing off or opening a pull request that changes backend, migration or frontend files.
---

Run `scripts/verify.sh [all|backend|frontend]` from the repository root.
The script states what it needs and stops if something is missing.

## Database

The backend checks write data. Use a disposable database, never the demo one.
If Docker is running, this one keeps nothing after it stops:

```bash
docker run --rm -d --name incident-verify --tmpfs /var/lib/postgresql/data \
  -e POSTGRES_DB=incidents_test -e POSTGRES_HOST_AUTH_METHOD=trust \
  -p 127.0.0.1:55499:5432 postgres:16-alpine
export DATABASE_URL='postgresql+psycopg://postgres@127.0.0.1:55499/incidents_test'
```

Wait for `docker exec incident-verify pg_isready -h 127.0.0.1` to succeed.
Afterwards run `docker stop incident-verify`, only if you started it.

## Report

Give the command, result, test count and commit. Say which parts were not run.
On failure, show the relevant output; do not weaken or skip tests.

This does not cover everything. Schema changes also need an upgrade from the
previous revision with existing rows, and changed user flows need a browser
check. See [AGENTS.md](../../../AGENTS.md#verify-and-hand-off).
