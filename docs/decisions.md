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

## ADR 006 — Bind recommendations and decisions to authenticated actors

Approved by Keith on 2026-12-24 in [issue #10](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/10)
after Gate 1 review. Supports FR-02, FR-11 and FR-16.

An authenticated Principal contains an actor and a set of roles. Every
existing local account keeps its existing actor, token and single role.
Extra analysts, approvers and multi-role principals exist only in tests.
FastAPI requires the appropriate role and takes all stored write actors
from that principal. Requests cannot supply an actor. The owner list stays
fixed, and corrective-action verification remains independent. Creation
without classification, metadata edits and archive history belong to #14.

The submission's conditional state/version update writes its snapshot,
recommendation ID and recommendation_author together. A review locks the
incident and checks stale version, state, identity and existing decision
first (409). The author cannot approve or reject their own submission (403).
A review stores the author, reviewer and exact snapshot together. Rejection
clears the active recommendation, ID and author, and returns to investigation.
A later submission gets a new ID and author. To start or continue remediation
and verify resolution, the recorded approval must match the incident, ID and
snapshot, have a nonblank approver and not be a review by the known author.

Migration 0011 adds nullable author columns to incidents and audit_events
with named checks requiring a nonblank author and a recommendation ID when
an author is present. Historical authors remain null. Deriving authors from
the historical lifecycle would be unsafe because those events recorded the
same analyst and did not bind the recommendation ID. A pending submission
with an unknown author cannot be approved (409). Reject and resubmit it.
A bound historical approval with an unknown author continues through
remediation, recovery, postmortem and closure. Existing history is preserved.

The local account endpoint returns actor and roles in place of role.
React displays the identity and roles, prevents self-review and makes rejection
available for unknown-author submissions. Server authorization remains decisive.

No index, new token, external identity provider or external service is
required. Row locking and the existing conditional updates keep concurrent
writes atomic. Tests exercise production local authentication and synthetic
multiple principals, denied and competing reviews, and preservation of
historical rows.

Deploy the backend, migration and React contract together. Stop legacy API
writers before applying 0011, then start the compatible backend and React
build. Do not allow mixed-version writes during deployment. Older code can
record decisions without the new authorship and self-review checks. It also
clears the recommendation ID without clearing the author on rejection, which
violates the 0011 incident check and returns 500 for a pending recommendation
with a known author. The failed transaction leaves the recommendation and
history unchanged. Older code accepts only the local-approver identity, so
a decision by another approver can also block further progress after a
code-only rollback.

A coordinated downgrade to 0010 is permitted only when both tables contain
no recorded authors. The migration locks both tables before checking this
condition. If any author exists, keep 0011 and roll forward with compatible
application code. Never clear recorded authors or bypass the check to enable
a downgrade. Future #12 must clear the author with the revoked active
recommendation while retaining the earlier review history.

## ADR 007 — Add automation portfolio demos outside the core

Keith approved adding Google Apps Script and Power Platform portions on
2026-12-24, to show enterprise workflow automation skills. Neither is
implemented yet.

Both live under `integrations/`. The core keeps running locally without
either one. FastAPI and PostgreSQL remain the only authority for incident
state, authorization and history.

- **Apps Script reporting** reads a dated export of synthetic data. It never
  calls a write endpoint and cannot change an incident, review or action.
- **Gemini** may draft summary text only. Deterministic code decides what is
  overdue or breached. Exported text is untrusted data, never instructions.
- **Power Platform approvals** is a separate demo with its own synthetic
  data. It does not read or write incidents, and an approval there never
  authorizes anything in the core.

Connecting either demo to the live API, or letting one write to it, needs a
new decision and the Gate 1 design review.

Scope and acceptance criteria are in the
[Apps Script](tasks/apps-script-reporting.md) and
[Power Platform](tasks/power-platform-approvals.md) task packets.

## ADR 008 — Resume an escalated investigation

Keith approved [#12](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/12)
and the [workflow core design](tasks/011-012-workflow-core.md) on 2026-12-24.
Supports FR-13, FR-14, FR-16 and WF-04.

After failed remediation or verification, only an authenticated Incident
Commander can return ESCALATED to INVESTIGATING. Closure rights alone do
not permit resume. FastAPI accepts a version and a trimmed, nonblank reason
of at most 2,000 characters. The actor comes from the authenticated principal.
All readers can see the reason. Use synthetic observations only.

One conditional update checks the active row, source state and version,
increments the version and clears the submitted snapshot, ID and author.
The same transaction appends the event with its reason, actor and team.
A failed insert rolls back both writes. Competing or replayed requests cannot
add a second event. Assignment, SLA clocks, evidence and decisions survive.
A new submission gets a new ID even for identical text. ADR 006 still
requires independent approval of that ID and snapshot before remediation.

Revision 0012 validates the new transition and allows a reason only on
resume events. Existing events keep a null reason. Schedule the table
lock and validation scan before enabling writers. Downgrade locks the
table before checking history and refuses to erase any resume. Roll forward
after first use. This adds one event per resume and no external service,
automatic retry, rollback or execution authority.
