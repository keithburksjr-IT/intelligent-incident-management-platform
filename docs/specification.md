# Platform specification reference

This is a public, condensed reference to
*Intelligent_Incident_Management_Platform_Specification.docx*. It preserves
the requirement identifiers, target workflows and acceptance boundaries.
It excludes private environment details and the original document's metadata.
Use the original for complete future requirements when available. Use
[architecture decisions](decisions.md), source and tests for current demo
policy. Raise unresolved authorization or execution questions before changing
behavior.

## Functional requirements and evidence

“Partial” means the demo exercises only the portion described. Local testing
does not establish readiness for external services or production.

| ID | Target | Local coverage |
| --- | --- | --- |
| FR-01 | UI, API and simulated alert ingestion | Partial. REST creation and repeatable synthetic seed |
| FR-02 | Validate input and permissions | Request schemas and FastAPI dependencies, tested in [API tests](../backend/tests/test_api.py) |
| FR-03 | Classify by operational category | Validated analyst inputs including Cybersecurity and AI Security |
| FR-04 | Calculate priority from impact and urgency | Versioned matrix and security priority floor |
| FR-05 | Detect related duplicates and link incidents | Planned. Unique request IDs only prevent exact replays |
| FR-06 | Route to a support team | Policy routing to support teams and Cyber/SOC, with legacy manual assignment |
| FR-07 | Calculate SLA deadlines and escalate overdue work | [Local deadline tracking and on-demand escalation](routing.md) |
| FR-08 | Investigate through authorized tools | Deferred. Evidence is synthetic |
| FR-09 | Retrieve versioned runbooks | Partial. A fixed excerpt accompanies the demo recommendation |
| FR-10 | Produce structured proposals supported by evidence | Partial. Analyst submits a recommendation |
| FR-11 | Require an authorized human decision | Approval binds the submitted ID and snapshot. See API tests |
| FR-12 | Execute only allowlisted simulator operations | Deferred. No executor exists |
| FR-13 | Confirm recovery | Manual synthetic observations in [recovery tests](../backend/tests/test_recovery.py) |
| FR-14 | Handle failures, retries, escalation and rollback | Partial. Failed recovery escalates. A Commander can resume investigation. No automatic retry or rollback |
| FR-15 | Notify affected users | Planned |
| FR-16 | Audit relevant human, system and agent actions | Partial. Decision, lifecycle, evidence and action histories in PostgreSQL |
| FR-17 | Report operational and agent performance | Planned. The React page handles review only |
| FR-18 | Record an evidence-backed postmortem and follow-up work | Manual postmortem and independent corrective actions in recovery tests |

## Workflows and acceptance

- **WF-01** receives an alert, validates and routes it, then begins investigation.
  The demo routes classified API input and uses manual investigation steps.
- **WF-02** binds an authorized decision to the proposal. Approval records a
  decision only. A separate request enters remediation. No code executes it.
- **WF-03** monitors SLA deadlines and routes escalations. The local analyst runs the sweep on demand.
  Scheduled checks and notifications remain deferred.
- **WF-04** verifies recovery, records the outcome and tracks follow-ups.
  See the [manual walkthrough](../README.md#manual-postman-walkthrough).

The primary sequence is NEW → ASSIGNED → INVESTIGATING → AWAITING_APPROVAL
→ REMEDIATING → VERIFYING → RESOLVED → CLOSED. Rejection returns to
INVESTIGATING. Failed remediation or verification enters ESCALATED.
Only the Incident Commander can resume INVESTIGATING with a reason and
the expected version. Preserve evidence and history, clear the active
submission and require fresh submission and approval ([ADR 008](decisions.md#adr-008--resume-an-escalated-investigation)).
Inconclusive
verification requires more evidence. DUPLICATE, FAILED and CANCELLED are
future exception states without implemented transitions.

For local acceptance, use synthetic inputs, reject invalid transitions,
require a matching approval and recovery evidence, preserve historical
decisions and require postmortem data before closure. Test denied and
concurrent writes against PostgreSQL. Verify migration compatibility and
reproduce the scenario from the README.

## Future release boundaries

The deterministic core still needs scheduled monitoring, reliable event delivery,
queues and a simulator. Later investigation tooling must use authorized,
schema-bound calls, cite evidence and abstain when uncertain. Execution needs
separate authorization, target and parameter binding, expiry, replay protection,
rollback and a restricted simulator. No model may directly execute changes.

Future release evidence includes authenticated service identities, least
privilege, correlated audit records, bounded retries, operational dashboards,
tested deployment and rollback, UI and end-to-end tests, and measured agent
quality on separate development and holdout cases. These targets remain
outside the local demo.
