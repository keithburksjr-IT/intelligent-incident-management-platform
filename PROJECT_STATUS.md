# Project status

**Next milestone** — [Epic 8, Workflow integrity and hardening](ROADMAP.md#epic-8--workflow-integrity-and-hardening).
The [React operations portal](ROADMAP.md#epic-9--react-operations-portal) follows in Epic 9.
The [automation portfolio track](ROADMAP.md#automation-portfolio-track) (Apps
Script and Power Platform) is planned and not started.

**Last verified application baseline** — [PR #23](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/pull/23)
merged into `main` at `19600c8`. [Main CI passed](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/actions/runs/51693865624).
Check the latest branch, diff and CI before relying on this snapshot.

## What works today

- React loads the latest incident and lets an approver review the exact submitted recommendation. The [manual Postman workbench](postman/incident-management-manual.postman_collection.json) covers the wider workflow.
- FastAPI and PostgreSQL handle synthetic HTTP 5xx incidents through verified recovery and closure. Approval records a decision. Remediation outcomes and recovery observations are submitted manually.
- Analysts submit postmortems. Incident Commanders and Problem Coordinators close incidents. Corrective actions continue independently and require verification by a Problem Coordinator who neither owns nor submitted the work.
- Stored workflow writes use the authenticated actor. A recommendation's author can neither approve nor reject it ([ADR 006](docs/decisions.md#adr-006--bind-recommendations-and-decisions-to-authenticated-actors)). Creation without classification, edits and archiving still record no history.
- Classified incidents receive a priority, assignment and SLA deadlines. Cybersecurity and AI Security route to Cyber/SOC. SLA checks run on demand. Older or manually assigned incidents can have `routing: null`.

## Verification evidence

PR #23 passed 51 tests on disposable PostgreSQL 16, through
[revision 0011](backend/migrations/versions/0011_recommendation_author.py), with a clean
`alembic check`. The Node 24 build and audit passed. An
[independent review](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/pull/23#issuecomment-8050747087)
also upgraded data created at revision 0010 and checked the review screen in a browser.
Desktop Postman was not verified. Stop older API processes before upgrading to
0011, and roll forward once recommendation authors are recorded.

Use [local setup](README.md#local-setup) and the [routing walkthrough](README.md#classification-routing-and-slas)
to reproduce the demo. Keep synthetic accounts separate. No live detection,
automatic scheduler, AI calls, cloud deployment or remediation executor is active.

## Epic 8 progress

[#9](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/9) is **delivered** in [PR #25](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/pull/25), merged at `82c1727`.
Compose binds PostgreSQL to `127.0.0.1:55432` and pytest requires an
explicit, nonblank process `DATABASE_URL`. [CI](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/actions/runs/51695405838) passed on `186bd4f`,
including the live port check, migration checks and API tests.
The [independent review](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/pull/25#issuecomment-8051189066) verified that the existing volume retained its data.

For existing local containers, rerun `docker compose up -d --wait db` to apply the new
binding to an existing demo container. An explicitly exported demo URL
can still be used by pytest.

[#15](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/15)
is implemented on the [PR #26](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/pull/26) branch, pending independent review and merge. The [task packet](docs/tasks/015-input-validation.md)
records the input boundaries. [Baseline CI](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/actions/runs/51698869760)
on the regression-only commit reproduced the defects (57 failed, 71 passed).
The implementation at `7d88d94` passed [PR CI](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/actions/runs/51699403399): 224 API tests on disposable PostgreSQL 16, Alembic upgrade through 0011 and drift check, Node 24 clean install, audit (0 vulnerabilities) and build. Desktop Postman and manual browser verification remain outstanding.

## Known limitations

Remaining issues are listed in delivery order.

| Epic 8 | Current limitation |
| --- | --- |
| [#15](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/15) | The fix is on the unmerged branch. Historically stored, unrepresentable evidence timestamps can still break reads; the README documents a read-only diagnostic. |
| [#11](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/11) | `transition_incident` commits internally, so callers cannot atomically combine it with other writes. |
| [#12](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/12) | `ESCALATED` is a dead end. Failed remediation or verification leaves no path to retry or closure. |
| [#13](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/13) | Routing is limited to `NEW`. Analysts cannot correct a misroute during investigation, and manual assignment accepts arbitrary teams. |
| [#14](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/14) | Creation, edits and archiving lack a complete history of actors and changes. |
| [#19](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/19) | Database waits can stall unrelated requests. The health check does not establish database readiness. |
| [#20](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/20) | Requests lack structured logs and IDs for tracing failures. |
| [#18](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/18) | CI lacks Python dependency audits and automated Postman smoke tests. |

Epic 9 starts with [#16](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/16) because React only shows the latest incident, which
can hide pending reviews. The README still describes the first slice and
lacks screenshots. Its rewrite follows in [#17](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/17).
[#24](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/24) then extends the portal to the whole workflow.

## Next handoff

Complete independent review of [#15](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/15)
before merging it. Only after merge, start [#11](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/11)
on its own branch.
The [approved decisions](ROADMAP.md#approved-decisions-pending-implementation)
for [#12](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/12) (Commander-only resume) and
[#13](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/13) (analyst reclassification with a reason) remain unimplemented.
