# Project status

**Next milestone** — [Epic 8, Workflow integrity and hardening](ROADMAP.md#epic-8--workflow-integrity-and-hardening).
The [React operations portal](ROADMAP.md#epic-9--react-operations-portal) follows in Epic 9.
The [automation portfolio track](ROADMAP.md#automation-portfolio-track) (Apps
Script and Power Platform) is planned and not started.

**Last verified application baseline** — [PR #30](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/pull/30)
(workflow core, #11 and #12) merged into `main` at `00693a9`.
[Main CI passed](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/actions/runs/51707871656) with 231 API tests, and the
[independent review](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/pull/30#issuecomment-8053112047) found no code,
security or migration defects. The [task packet](docs/tasks/011-012-workflow-core.md) records the scope.
Check the latest branch, diff and CI before relying on this snapshot.

## What works today

- React loads the latest incident and lets an approver review the exact submitted recommendation. The [manual Postman workbench](postman/incident-management-manual.postman_collection.json) covers the wider workflow.
- FastAPI and PostgreSQL handle synthetic HTTP 5xx incidents through verified recovery and closure. Approval records a decision. Remediation outcomes and recovery observations are submitted manually.
- Only an Incident Commander can [resume an escalated investigation](README.md#resume-an-escalated-investigation). Earlier approvals and evidence remain visible. Remediation requires a new submission and independent approval.
- Analysts submit postmortems. Incident Commanders and Problem Coordinators close incidents. Corrective actions continue independently and require verification by a Problem Coordinator who neither owns nor submitted the work.
- Stored workflow writes use the authenticated actor. A recommendation's author can neither approve nor reject it ([ADR 006](docs/decisions.md#adr-006--bind-recommendations-and-decisions-to-authenticated-actors)). Creation without classification, edits and archiving still record no history.
- Classified incidents receive a priority, assignment and SLA deadlines. Cybersecurity and AI Security route to Cyber/SOC. SLA checks run on demand. Older or manually assigned incidents can have `routing: null`.

## Verification evidence

[Workflow core CI](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/actions/runs/51705399659)
at `febddad` passed 231 tests on PostgreSQL 16, upgrade through
[0012](backend/migrations/versions/0012_resume_investigation.py), Alembic drift check,
Node 24 clean install, audit (zero vulnerabilities) and build. Tests cover
both failure paths through closure, competing resumes and downgrade protection.
Roll forward after the first resume. Desktop Postman was not exercised.

Earlier PR #23 passed 51 tests on disposable PostgreSQL 16, through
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
was delivered in [PR #26](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/pull/26), merged at `929cb68`. The [task packet](docs/tasks/015-input-validation.md)
records the input boundaries. [Baseline CI](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/actions/runs/51698869760)
on the regression-only commit reproduced the defects (57 failed, 71 passed).
The implementation at `7d88d94` passed [PR CI](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/actions/runs/51699403399): 224 API tests on disposable PostgreSQL 16, Alembic upgrade through 0011 and drift check, Node 24 clean install, audit (0 vulnerabilities) and build. Desktop Postman and manual browser verification remain outstanding.

**Workflow core (#11 and #12)** — Routes commit transitions and related
writes together. Resume clears the active recommendation, ID and author.
[ADR 008](docs/decisions.md#adr-008--resume-an-escalated-investigation) records
the Commander permission and migration policy.

## Known limitations

Remaining issues are listed in delivery order.

| Epic 8 | Current limitation |
| --- | --- |
| [#15](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/15) | Historically stored, unrepresentable evidence timestamps can still break reads; the README documents a read-only diagnostic. |
| [#13](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/13) | Routing is limited to `NEW`. Analysts cannot correct a misroute during investigation, and manual assignment accepts arbitrary teams. |
| [#14](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/14) | Creation, edits and archiving lack a complete history of actors and changes. |
| [#19](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/19) | Database waits can stall unrelated requests. The health check does not establish database readiness. |
| [#20](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/20) | Requests lack structured logs and IDs for tracing failures. |
| [#18](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/18) | CI lacks Python dependency audits and automated Postman smoke tests. |

Epic 9 starts with [#16](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/16) because React only shows the latest incident, which
can hide pending reviews. The README lacks
screenshots. Its front-page rewrite follows in [#17](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/17).
[#24](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/24) then extends the portal to the whole workflow.

## Next handoff

The [Epic 8 delivery plan](ROADMAP.md#epic-8--workflow-integrity-and-hardening)
places [#13](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/13)
in a separate PR after workflow core. Start from the merged baseline and
review the [approved analyst reclassification policy](ROADMAP.md#approved-decisions-pending-implementation).
Operations follows in one PR covering #14, #19, #20 and #18 in order.
