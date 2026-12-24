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

## Epic 8 — React operations portal

**Proposed outcome.** An operator can find incidents beyond the latest one,
understand their urgency and see which work remains after recovery.
Start with FR-17 operational reporting, using FR-07 SLA data, FR-11 reviews,
FR-16 history and FR-18 follow-ups. Preserve [ADRs 001–005](docs/decisions.md).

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

## Proposed sequence after the portal

| Epic | Outcome |
| --- | --- |
| 9 | Persist pending events and process them with retry and duplicate protection |
| 10 | Schedule SLA checks, simulate notifications and expose failed workflow recovery |
| 11 | Ingest and correlate synthetic alerts, preserving links between related incidents |
| 12 | Retrieve versioned runbooks with traceable sources |
| 13 | Investigate synthetic evidence with bounded AI assistance |
| 14 | Produce structured recommendations with evidence and an abstention path |
| 15 | Review AI security and governance before granting tool access or introducing controlled simulator execution |
| 16 | Evaluate quality, safety, failures and cost on held-out scenarios |
| 17–21 | Plan Entra identity, Azure infrastructure, messaging and workflows, observability, resilience and portfolio release |

Apply the [design review requirements](AGENTS.md#gate-1-design-review) before
sensitive changes, including any earlier agent tool access. An epic number
never grants execution authority. Keep the separate troubleshooting lab
read-only. Optional Power Platform integration requires its own decision.
