# Project roadmap

Use [project status](PROJECT_STATUS.md) for the verified baseline and
[the specification reference](docs/specification.md) for requirement coverage.
The sequence below is proposed. Each epic needs its own scope and review.
Keep the core runnable locally with synthetic data and no Power Platform dependency.

## Delivered through Epic 7

| Milestone | Delivered capability |
| --- | --- |
| Foundation and Epics 1–3 | Local API and UI, roles, lifecycle, recommendation-bound decisions and authorized entry into remediation |
| Epic 4 | Synthetic outcomes and independent recovery verification |
| Epic 5 | Postmortems, closure and corrective-action tracking |
| Epic 6 | Workflow constraints, modular routers, migration tests and CI checks |
| Epic 7 | Classification, priority, team routing, Cyber/SOC and on-demand SLA escalation |

## Epic 8 — Workflow integrity and hardening

Work in this order. See [known limitations](PROJECT_STATUS.md#known-limitations)
for the current impact of each issue.

1. [#9](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/9) Bind local PostgreSQL to loopback and prevent accidental test use of the demo database. **Delivered** in [PR #25](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/pull/25).
2. [#15](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/15) Reject malformed input and extreme dates with 422 before they can break incident reads. **Implemented** on [PR #26](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/pull/26) (CI passed; independent review and merge pending).
3. [#10](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/10) Use authenticated actors throughout the workflow and prevent self-review. **Delivered** in [PR #23](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/pull/23), recorded in [ADR 006](docs/decisions.md#adr-006--bind-recommendations-and-decisions-to-authenticated-actors).
4. [#11](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/11) Let callers commit each transition and related writes in one transaction. **Next** after #15 merges.
5. [#12](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/12) Allow an authorized return from `ESCALATED` to `INVESTIGATING`.
6. [#13](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/13) Preserve routing history across reclassification and validate manual teams.
7. [#14](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/14) Record creation, edits and archiving with actor and change history.
8. [#19](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/19) Bound database waits and add a readiness check.
9. [#20](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/20) Correlate structured request and error logs by request ID.
10. [#18](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/18) Audit Python dependencies and run the Postman smoke collection in CI.

### Approved decisions pending implementation

Keith approved the following on 2026-12-24. Record the decisions in
[ADRs](docs/decisions.md) with their respective implementation PRs.

- **[#12](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/12) — Only the Incident Commander may resume an escalated incident.**
  Require the expected version and a nonblank reason. Clear the active
  recommendation and author, preserve history and require a new submission
  and approval before remediation can restart.
- **[#13](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/13) — Only analysts may reclassify, with a required reason.** Limit this
  to `ASSIGNED` and `INVESTIGATING` with the expected version. Preserve each
  routing decision and the original SLA start time. Update ADR 005 and
  define how changed deadlines affect existing escalations.

Gate 1 design review is recommended for [#12](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/12) and [#13](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/13). Neither role decision
grants new permissions in the current application.

## Epic 9 — React operations portal

Start with [#16](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/16), the incident queue and detail view. Then rewrite the README
front page in [#17](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/17) using screenshots and a walkthrough of the working portal.
[#24](https://github.com/keithburksjr-IT/intelligent-incident-management-platform/issues/24) then extends the portal to the whole workflow, in separate
pull requests. It depends on #16, #12 and #13.

**Proposed outcome.** An operator can find incidents beyond the latest one,
understand their urgency and see which work remains after recovery.
Start with FR-17 operational reporting, using FR-07 SLA data, FR-11 reviews,
FR-16 history and FR-18 follow-ups. Follow the [accepted decisions](docs/decisions.md) in force after Epic 8.

- Show an incident queue with priority, state, team and SLA indicators.
  Support filtering, pagination and opening a specific record.
- Show evidence, decision and lifecycle history, postmortem snapshots and
  current corrective work. Preserve existing approver review and server-side
  permissions. Handle stale responses without showing a false success.
- Define whether summaries cover a page, filtered results or all incidents.
  Label their scope. Check API coverage before adding endpoints. Keep missing
  routing data distinct from a met SLA.
- Demonstrate a manual incident, a Cyber/SOC breach and a closed incident
  with open work. Verify empty, loading, denied and error states, refresh,
  keyboard use and narrow screens. Exercise the changed flows in a browser.
- Keep background processing, live integrations, AI, agent metrics and
  execution outside this slice. Current approval and closure rules stay in force.

## Automation portfolio track

Approved on 2026-12-24 ([ADR 007](docs/decisions.md#adr-007--add-automation-portfolio-demos-outside-the-core)).
It runs beside the numbered epics and is not started.

| Order | Outcome |
| --- | --- |
| 1 | [Apps Script reporting](docs/tasks/apps-script-reporting.md): Sheets import, digest, Gemini summary and a read-only web app |
| 2 | [Power Platform approvals](docs/tasks/power-platform-approvals.md): a separate approval demo, blocked until an environment is confirmed |

## Proposed sequence after the portal

| Epic | Outcome |
| --- | --- |
| 10 | Persist pending events and process them with retry and duplicate protection |
| 11 | Schedule SLA checks, simulate notifications and expose failed workflow recovery |
| 12 | Ingest and correlate synthetic alerts, preserving links between related incidents |
| 13 | Retrieve versioned runbooks with traceable sources |
| 14 | Investigate synthetic evidence with bounded AI assistance |
| 15 | Produce structured recommendations with evidence and an abstention path |
| 16 | Review AI security and governance before granting tool access or introducing controlled simulator execution |
| 17 | Evaluate quality, safety, failures and cost on held-out scenarios |
| 18–22 | Plan Entra identity, Azure infrastructure, messaging and workflows, observability, resilience and portfolio release |

Apply the [design review requirements](AGENTS.md#gate-1-design-review) before
sensitive changes, including any earlier agent tool access. An epic number
never grants execution authority. Keep the separate troubleshooting lab
read-only. Connecting Power Platform to the core requires its own decision.
