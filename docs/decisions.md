# Accepted architecture decisions

## ADR 001 — Keep workflow authority in FastAPI

Multiple clients can submit the same operation. Enforce authorization,
proposal binding, source state and optimistic version checks on the server.
Use one PostgreSQL transaction for each accepted write and its history.
A stale client must reload after a conflict. Keep related endpoints in
separate routers inside one application so they can share transactions.

## ADR 002 — Separate incident closure from corrective work

An analyst records impact, cause, resolution and assigned work. An Incident
Commander or Problem Coordinator closes the resolved incident. The immutable
postmortem snapshot records the initial assignment. Live actions have separate
versions and timestamps. Only a Problem Coordinator independent of the owner
and submitter can verify completion. Rejection requires a fresh submission.
Older DONE snapshots retain that label, but imported work requires verification.

## ADR 003 — Validate stored workflow values in PostgreSQL

Revision 0009 uses named CHECK constraints for supported incident states,
allowed event transitions, decisions, recovery kind/result pairs, historical
snapshot labels and both live and recorded action statuses. New states need
an explicit migration before writers can emit them. The API remains responsible
for permissions, sequencing and evidence. No indexes are added without measured
query evidence.

Upgrade validates existing rows in a transaction. An unexpected value aborts
the upgrade without rewriting history. Inspect the named constraint and the
source data before deciding how to reconcile the record. Never silently map
an unknown historical decision to an approval. Validation scans and locks
tables, so assess the maintenance window before using larger datasets.
Downgrading 0009 to 0008 removes only these checks. Older revisions have
different downgrade limits.

## ADR 004 — Test migrations and dependencies in CI

Run migrations on fresh PostgreSQL and compare Alembic metadata with the
database. Exercise the actual checks with invalid writes because schema
autogeneration alone does not verify their behavior. Regression tests use
private schemas in rolled-back transactions, including upgrades from earlier
revisions and blocked downgrades.

Use Node 24 and audit the full npm lockfile including development tools.
High and critical advisories fail CI. Lower severities remain visible for
review. The audit requires registry access and can fail during an outage.
No automatic dependency fixes run in CI.

## ADR 005 — Freeze routing decisions and keep SLA escalation independent

A classified create and a versioned route request share the same NEW →
ASSIGNED transition. FastAPI validates structured inputs and records the
rule version, reasoning, team and deadlines in the same transaction.
An ordinary category with a security indicator goes to Cyber/SOC.
Read [the policy](routing.md) for the priority floor and clock rules.

Keep the rules in version control so a local reviewer can reproduce the
decision without a tenant, connector or external workflow engine. A
Power Automate flow could coordinate an authorized check later. PostgreSQL
remains the source of truth for deduplication and recovery history.

The clock starts at incident creation. An SLA breach requires visibility
while work continues. Record a separate escalation per incident and target
instead of entering the recovery failure state. A local sweep locks eligible
incidents in ID order while loading history. This is suitable for demo
volumes. Before scheduled production use, measure contention and consider
bounded batches and notification delivery.
