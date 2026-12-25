# Classification, routing and SLA policy v1

FR-03, FR-04, FR-06 and FR-07 require deterministic classification, priority,
team assignment and escalation. The specification leaves exact rules, clock
semantics and escalation authority open. These are synthetic demo choices.

An analyst supplies a service, a supported category/subcategory pair, impact
and urgency. A classified create goes directly through NEW → ASSIGNED in
one transaction. An analyst may also classify and route an existing NEW
incident using its current version. Older clients may still create NEW
incidents and manually assign them. Manual assignments have no calculated
SLA. Classification is a one-time decision. Store the policy version, inputs,
reason, assignment and deadlines with the decision. Never infer security
events from untrusted title or description text. Classification requests
reject null characters and lone Unicode surrogates with 422, before any
routing decision is recorded. The routing matrix and policy version are
unchanged.

| Impact / urgency | High | Medium | Low |
| --- | --- | --- | --- |
| High | P1 | P2 | P3 |
| Medium | P2 | P3 | P4 |
| Low | P3 | P4 | P4 |

Application, Database, Network and Infrastructure go to their support or
operations teams. Unclassified goes to Service Desk. Cybersecurity and
AI Security always go to Cyber/SOC. A structured security indicator takes
precedence over ordinary routing. Data exposure, unauthorized access,
unauthorized agent activity, potential data leakage and agent permission
violations have a P2 minimum. P1 stays P1. Security routing grants no
extra permissions. The existing human approval gate remains mandatory.

| Priority | Response | Resolution |
| --- | --- | --- |
| P1 | 15 min | 4 h |
| P2 | 30 min | 8 h |
| P3 | 1 h | 24 h |
| P4 | 4 h | 72 h |

Use continuous elapsed time from server creation, including time spent
waiting for approval. First entry into INVESTIGATING stops the response
clock. First RESOLVED stops the resolution clock. Exact deadlines count
as met. An unresolved ESCALATED incident stays on the clock. Missed targets
remain breached after late completion. Reads compute status without writes.

An analyst runs an on-demand SLA sweep. Record one durable escalation to
the Incident Commander per missed target, including late completions first
noticed by the sweep. Escalations are separate from lifecycle transitions.
They never overwrite the team, version, approval or recovery status. No
background scheduler, notifications or external remediation run here.
