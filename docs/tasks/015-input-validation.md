# Epic 8 · Issue #15 task packet

Base: main at 82c1727 (PR #25 merged; prerequisite #9 delivered).
Issue: https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/15

## Objective and scope

Reject malformed input before it can persist or consume unbounded request
memory (FR-01, FR-02). One invalid evidence timestamp must not break reads
for all users. Cover all JSON text, including nested classification, review,
recovery and corrective-action fields; bound pagination and corrective-action
identifiers; reject past due dates on creation and assignment only.

Use inclusive limits: Unix epoch (1970-01-01 00:00:00 UTC) through server UTC
now plus five minutes for observed_at; zero through PostgreSQL signed int32
maximum for offsets and one through that maximum for action IDs; UTC today
or later for corrective due dates; 1 MiB (1,048,576 bytes) per HTTP request
body. These are operational bounds selected within the issue's proposed
range and 1 MB limit; no new routing or authorization policy.

- Validate aware timestamps after safe UTC conversion, before any write.
- Bound the body at the ASGI receive boundary using actual byte counts,
  reject malformed JSON text (including nulls and lone surrogates), and
  return bounded validation errors without reflecting request input.
- Apply date validation to input types only; preserve historical readable
  timestamps, overdue actions and immutable snapshots.
- No schema change or migration, no existing row rewrite, no rate limiting,
  no new dependencies, no lifecycle, role, routing-rule or portal work.

## Implementation and acceptance

Likely files: app/main.py, app/schemas.py, app/incidents.py, app/actions.py,
a small request validation middleware and backend tests; README API notes,
routing input notes, project status and roadmap. ADRs 001–006 remain intact:
authorization and approval binding on the server, deterministic routing,
versioned atomic writes, immutable history and independent verification.

Test both timezone overflow directions, inside/outside date and integer
limits, malformed text across request fields, exact and oversized body
limits (including streamed bodies), past/today/future due dates and stored
overdue data. Rejected requests must leave row counts, versions and history
unchanged; list/latest remain readable. Keep valid non-ASCII text and
existing successful workflow behavior. Document a read-only diagnostic for
unrepresentable historical evidence timestamps, with no silent repair.
Rollback is a code revert; it restores the input vulnerability. No
database downgrade is required.

Run README Verify on disposable PostgreSQL, plus API integration checks
for rejected writes and successful reads. Record exact results in the PR;
independent review is still required before merge.
