# Epic 8 workflow core

Keith approved this design on 2026-12-24. Implement #11 before #12 on
the authenticated actor baseline (#10). See FR-13, FR-14, FR-16, WF-04
and ADRs 001, 003 and 006.

1. **#11** Move commit ownership from incident_store.transition_incident
   to the incident, recovery and closure routes. Both callers of route_new
   commit once. Keep create inside its integrity handler. Test fresh reads,
   rollback and commit count. Compare OpenAPI before #12. No contract,
   permission or schema change. Revert as one unit if writes disappear.
2. **#12** Failed remediation or verification strands incidents. Only a
   Commander may POST /api/v1/incidents/{incident_id}/resume with the
   expected version and a trimmed reason (1–2000 characters). Atomically
   move ESCALATED to INVESTIGATING, clear the active proposal, ID and author,
   increment once and append the authenticated event. Preserve assignment,
   SLA, decisions and evidence. Return nullable resume_reason in event history.
   Require fresh submission and independent approval even for identical text.
   Document in ADR 008, specification, README and manual Postman collection.

Update auth, recovery, store, schemas and models. Revision 0012 extends the
transition check and adds a constrained reason. Lock before downgrade and
refuse history loss. Roll forward after first use. Test populated upgrade,
downgrade, denials, races, rollback, both failure paths through closure and
old/new approval binding. Run scripts/verify.sh against disposable PostgreSQL.
No execution, automatic retry, portal, reclassification or infrastructure.
Record the three-PR sequence and handoff in ROADMAP and PROJECT_STATUS.
