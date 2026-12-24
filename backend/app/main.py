from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from .actions import record_event, router as actions_router
from .auth import Principal, require_closer, LocalRole, local_role, require_analyst, require_approver
from .database import get_db
from .models import ActionItem, CorrectiveAction, AuditEvent, Evidence, Incident, LifecycleEvent, Postmortem, RecoveryEvidence
from .schemas import (
    AssignIncident, AuditEventOut, SubmitPostmortem, IncidentCreate, IncidentOut, IncidentVersion,
    PatchIncident, Recommendation, RecommendationVersion, RecoveryReport, RecoveryVerification,
    RemediationOutcome, ReplaceIncident, ReviewIn, SubmitRecommendation,
)

DEMO_RECOMMENDATION = Recommendation(
    summary="Inspect the failing endpoint logs using the request ID, then reproduce the request in a safe environment.",
    runbook_excerpt=(
        "For an HTTP 500, correlate logs by request ID to isolate the exception and affected code path. "
        "Reproduce safely, correct the underlying fault, and verify the endpoint returns its expected response "
        "without creating new 500 events."
    ),
)


app = FastAPI(title="Incident Management API", version="0.1.0")
app.include_router(actions_router)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def active_incidents():
    return select(Incident).where(Incident.archived_at.is_(None))


def incident_query():
    return active_incidents().options(
        selectinload(Incident.evidence),
        selectinload(Incident.audit_events),
        selectinload(Incident.lifecycle_events),
        selectinload(Incident.recovery_evidence),
        selectinload(Incident.postmortem).selectinload(Postmortem.actions),
    )


def load_incident(db: Session, incident_id: UUID | None = None) -> Incident | None:
    query = incident_query()
    if incident_id:
        query = query.where(Incident.id == incident_id)
    else:
        query = query.order_by(Incident.created_at.desc(), Incident.id.desc()).limit(1)
    return db.scalar(query)


def serialize(incident: Incident) -> IncidentOut:
    incident.audit_events.sort(key=lambda event: event.created_at, reverse=True)
    return IncidentOut.model_validate(
        {
            "id": incident.id,
            "title": incident.title,
            "description": incident.description,
            "status": incident.status,
            "assigned_team": incident.assigned_team,
            "version": incident.version,
            "created_at": incident.created_at,
            "evidence": incident.evidence,
            "recommendation": (
                incident.submitted_recommendation
                if incident.submitted_recommendation is not None
                else DEMO_RECOMMENDATION
            ),
            "recommendation_id": incident.recommendation_id,
            "audit_events": incident.audit_events,
            "lifecycle_events": incident.lifecycle_events,
            "recovery_evidence": incident.recovery_evidence,
            "postmortem": incident.postmortem,
        }
    )


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post(
    "/api/v1/incidents",
    response_model=IncidentOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_analyst)],
)
def create_incident(payload: IncidentCreate, db: Session = Depends(get_db)) -> IncidentOut:
    incident = Incident(
        title=payload.title, description=payload.description, created_at=datetime.now(timezone.utc),
    )
    incident.evidence.append(
        Evidence(**payload.model_dump(exclude={"title", "description"}))
    )
    db.add(incident)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if getattr(getattr(exc.orig, "diag", None), "constraint_name", None) == "ix_evidence_request_id":
            raise HTTPException(status_code=409, detail="Request ID already exists") from exc
        raise
    return serialize(incident)


@app.get("/api/v1/incidents", response_model=list[IncidentOut], dependencies=[Depends(local_role)])
def list_incidents(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[IncidentOut]:
    query = incident_query().order_by(Incident.created_at.desc(), Incident.id.desc())
    return [serialize(incident) for incident in db.scalars(query.offset(offset).limit(limit))]


@app.get("/api/v1/incidents/{incident_id}", response_model=IncidentOut, dependencies=[Depends(local_role)])
def get_incident(incident_id: UUID, db: Session = Depends(get_db)) -> IncidentOut:
    incident = load_incident(db, incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    return serialize(incident)


@app.get("/api/incidents/latest", response_model=IncidentOut, dependencies=[Depends(local_role)])
def latest_incident(db: Session = Depends(get_db)) -> IncidentOut:
    incident = load_incident(db)
    if not incident:
        raise HTTPException(status_code=404, detail="No incident found. Run the seed command first.")
    return serialize(incident)


def lock_incident(db: Session, incident_id: UUID, expected_version: int) -> Incident:
    incident = db.scalar(active_incidents().where(Incident.id == incident_id).with_for_update())
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    if incident.version != expected_version:
        raise HTTPException(status_code=409, detail="Incident version is stale")
    return incident


def edit_incident(
    db: Session, incident_id: UUID, payload: ReplaceIncident | PatchIncident,
) -> IncidentOut:
    incident = lock_incident(db, incident_id, payload.expected_version)
    if incident.status not in {"NEW", "ASSIGNED", "INVESTIGATING"}:
        raise HTTPException(status_code=409, detail="Incident metadata is locked during approval")
    if "title" in payload.model_fields_set:
        incident.title = payload.title
    if "description" in payload.model_fields_set:
        incident.description = payload.description
    incident.version += 1
    db.commit()
    return serialize(incident)


@app.put("/api/v1/incidents/{incident_id}", response_model=IncidentOut, dependencies=[Depends(require_analyst)])
def replace_incident(
    incident_id: UUID, payload: ReplaceIncident, db: Session = Depends(get_db),
) -> IncidentOut:
    return edit_incident(db, incident_id, payload)


@app.patch("/api/v1/incidents/{incident_id}", response_model=IncidentOut, dependencies=[Depends(require_analyst)])
def patch_incident(
    incident_id: UUID, payload: PatchIncident, db: Session = Depends(get_db),
) -> IncidentOut:
    return edit_incident(db, incident_id, payload)


@app.delete(
    "/api/v1/incidents/{incident_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_analyst)],
)
def archive_incident(
    incident_id: UUID,
    expected_version: int = Query(ge=1, le=2_147_483_647),
    db: Session = Depends(get_db),
) -> None:
    incident = lock_incident(db, incident_id, expected_version)
    if incident.status != "NEW":
        raise HTTPException(status_code=409, detail="Only NEW incidents can be archived")
    incident.archived_at = datetime.now(timezone.utc)
    incident.version += 1
    db.commit()


def transition_incident(
    db: Session,
    incident_id: UUID,
    expected_version: int,
    *,
    from_status: str,
    to_status: str,
    invalid_state_detail: str,
    actor: str = "local-analyst",
    team: str | None = None,
    recommendation: Recommendation | None = None,
) -> IncidentOut:
    # Matching the state and version in the UPDATE lets only one concurrent request win.
    statement = update(Incident).where(
        Incident.id == incident_id,
        Incident.archived_at.is_(None),
        Incident.status == from_status,
        Incident.version == expected_version,
    ).values(status=to_status, version=Incident.version + 1)
    if team is not None:
        statement = statement.values(assigned_team=team)
    if recommendation is not None:
        statement = statement.values(
            submitted_recommendation=recommendation.model_dump(),
            recommendation_id=uuid4(),
        )
    updated = db.execute(
        statement.returning(Incident.id, Incident.assigned_team)
    ).one_or_none()
    if updated is None:
        incident = db.scalar(active_incidents().where(Incident.id == incident_id))
        if incident is None:
            raise HTTPException(status_code=404, detail="Incident not found")
        if incident.version != expected_version:
            raise HTTPException(status_code=409, detail="Incident version is stale")
        raise HTTPException(status_code=409, detail=invalid_state_detail)

    db.add(LifecycleEvent(
        incident_id=updated.id,
        from_status=from_status,
        to_status=to_status,
        assigned_team=updated.assigned_team,
        actor=actor,
    ))
    incident = db.scalars(incident_query().where(Incident.id == updated.id)).one()
    db.commit()
    return serialize(incident)


@app.post(
    "/api/v1/incidents/{incident_id}/assign",
    response_model=IncidentOut,
    dependencies=[Depends(require_analyst)],
)
def assign_incident(
    incident_id: UUID, assignment: AssignIncident, db: Session = Depends(get_db),
) -> IncidentOut:
    return transition_incident(
        db, incident_id, assignment.expected_version,
        from_status="NEW",
        to_status="ASSIGNED",
        invalid_state_detail="Only NEW incidents can be assigned",
        team=assignment.team,
    )


@app.post(
    "/api/v1/incidents/{incident_id}/investigate",
    response_model=IncidentOut,
    dependencies=[Depends(require_analyst)],
)
def start_investigation(
    incident_id: UUID, payload: IncidentVersion, db: Session = Depends(get_db),
) -> IncidentOut:
    return transition_incident(
        db, incident_id, payload.expected_version,
        from_status="ASSIGNED",
        to_status="INVESTIGATING",
        invalid_state_detail="Only ASSIGNED incidents can enter investigation",
    )


@app.post(
    "/api/v1/incidents/{incident_id}/submit-for-approval",
    response_model=IncidentOut,
    dependencies=[Depends(require_analyst)],
)
def submit_for_approval(
    incident_id: UUID, payload: SubmitRecommendation, db: Session = Depends(get_db),
) -> IncidentOut:
    return transition_incident(
        db, incident_id, payload.expected_version,
        from_status="INVESTIGATING",
        to_status="AWAITING_APPROVAL",
        invalid_state_detail="Only INVESTIGATING incidents can be submitted for approval",
        recommendation=payload.recommendation,
    )


def require_matching_approval(db: Session, incident: Incident, recommendation_id: UUID) -> None:
    if (
        not incident.assigned_team
        or incident.recommendation_id != recommendation_id
        or incident.submitted_recommendation is None
    ):
        raise HTTPException(status_code=409, detail="Current submitted recommendation and assigned team are required")

    approval = db.scalar(select(AuditEvent).where(
        AuditEvent.incident_id == incident.id,
        AuditEvent.recommendation_id == recommendation_id,
        AuditEvent.decision == "approved",
        AuditEvent.actor == "local-approver",
    ))
    if approval is None or approval.recommendation_snapshot != incident.submitted_recommendation:
        raise HTTPException(status_code=409, detail="An approval matching the current recommendation is required")


@app.post(
    "/api/v1/incidents/{incident_id}/start-remediation",
    response_model=IncidentOut,
    dependencies=[Depends(require_approver)],
)
def start_remediation(
    incident_id: UUID, payload: RecommendationVersion, db: Session = Depends(get_db),
) -> IncidentOut:
    incident = lock_incident(db, incident_id, payload.expected_version)
    if incident.status != "AWAITING_APPROVAL":
        raise HTTPException(status_code=409, detail="Only AWAITING_APPROVAL incidents can enter remediation")
    require_matching_approval(db, incident, payload.recommendation_id)

    incident.status = "REMEDIATING"
    incident.version += 1
    db.add(LifecycleEvent(
        incident_id=incident.id,
        from_status="AWAITING_APPROVAL",
        to_status="REMEDIATING",
        assigned_team=incident.assigned_team,
        actor="local-approver",
    ))
    db.commit()
    return serialize(incident)


def lock_recovery_report(
    db: Session, incident_id: UUID, report: RecoveryReport, source_state: str,
) -> Incident:
    incident = lock_incident(db, incident_id, report.expected_version)
    existing = db.scalar(select(RecoveryEvidence.id).where(
        RecoveryEvidence.incident_id == incident.id,
        RecoveryEvidence.report_id == report.report_id,
    ))
    if existing is not None:
        raise HTTPException(status_code=409, detail="Recovery report already recorded")
    if incident.status != source_state:
        raise HTTPException(status_code=409, detail=f"Report requires incident in {source_state}")
    require_matching_approval(db, incident, report.recommendation_id)
    return incident


def save_recovery_report(
    db: Session,
    incident: Incident,
    evidence: RecoveryEvidence,
    next_state: str,
) -> IncidentOut:
    incident.recovery_evidence.append(evidence)
    incident.version += 1
    if incident.status != next_state:
        incident.lifecycle_events.append(LifecycleEvent(
            from_status=incident.status,
            to_status=next_state,
            assigned_team=incident.assigned_team,
            actor=evidence.actor,
        ))
        incident.status = next_state
    db.flush()
    response = serialize(incident)
    db.commit()
    return response


@app.post(
    "/api/v1/incidents/{incident_id}/remediation-outcome",
    response_model=IncidentOut,
    dependencies=[Depends(require_approver)],
)
def record_remediation_outcome(
    incident_id: UUID, payload: RemediationOutcome, db: Session = Depends(get_db),
) -> IncidentOut:
    incident = lock_recovery_report(db, incident_id, payload, "REMEDIATING")
    evidence = RecoveryEvidence(
        report_id=payload.report_id,
        recommendation_id=payload.recommendation_id,
        kind="remediation_outcome",
        result=payload.outcome,
        details={"note": payload.note},
        actor="local-approver",
    )
    next_state = "VERIFYING" if payload.outcome == "succeeded" else "ESCALATED"
    return save_recovery_report(db, incident, evidence, next_state)


def recovery_passed(codes: list[int]) -> bool:
    return len(codes) == 3 and all(200 <= code < 300 for code in codes)


@app.post(
    "/api/v1/incidents/{incident_id}/verify-recovery",
    response_model=IncidentOut,
    dependencies=[Depends(require_analyst)],
)
def verify_recovery(
    incident_id: UUID, payload: RecoveryVerification, db: Session = Depends(get_db),
) -> IncidentOut:
    incident = lock_recovery_report(db, incident_id, payload, "VERIFYING")
    if not any(event.endpoint == payload.endpoint for event in incident.evidence):
        raise HTTPException(status_code=409, detail="Verification endpoint must match incident evidence")

    codes = payload.status_codes
    if any(code >= 500 for code in codes):
        result, next_state = "failed", "ESCALATED"
    elif recovery_passed(codes):
        result, next_state = "passed", "RESOLVED"
    else:
        result, next_state = "inconclusive", "VERIFYING"
    evidence = RecoveryEvidence(
        report_id=payload.report_id,
        recommendation_id=payload.recommendation_id,
        kind="recovery_verification",
        result=result,
        details={"endpoint": payload.endpoint, "status_codes": codes},
        actor="local-analyst",
    )
    return save_recovery_report(db, incident, evidence, next_state)


@app.get("/api/local/me")
def get_local_role(role: LocalRole = Depends(local_role)) -> dict[str, LocalRole]:
    return {"role": role}


@app.post(
    "/api/incidents/{incident_id}/reviews",
    response_model=AuditEventOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_approver)],
)
def review_incident(incident_id: UUID, review: ReviewIn, db: Session = Depends(get_db)) -> AuditEvent:
    # The incident lock serializes decisions with competing decisions and lifecycle writes.
    incident = lock_incident(db, incident_id, review.expected_version)
    if (
        incident.status != "AWAITING_APPROVAL"
        or incident.recommendation_id != review.recommendation_id
        or incident.submitted_recommendation is None
    ):
        raise HTTPException(status_code=409, detail="Recommendation is not pending for this incident")
    if db.scalar(select(AuditEvent.id).where(AuditEvent.recommendation_id == review.recommendation_id)) is not None:
        raise HTTPException(status_code=409, detail="Recommendation already has a decision")

    event = AuditEvent(
        incident_id=incident.id,
        decision=review.decision,
        note=review.note.strip(),
        recommendation_id=incident.recommendation_id,
        recommendation_snapshot=incident.submitted_recommendation,
        actor="local-approver",
    )
    db.add(event)
    incident.version += 1
    if review.decision == "rejected":
        db.add(LifecycleEvent(
            incident_id=incident.id,
            from_status="AWAITING_APPROVAL",
            to_status="INVESTIGATING",
            assigned_team=incident.assigned_team,
            actor="local-approver",
        ))
        incident.status = "INVESTIGATING"
        incident.recommendation_id = None
        incident.submitted_recommendation = None
    db.commit()
    db.refresh(event)
    return event


def require_resolution(db: Session, incident: Incident, report_id: UUID) -> None:
    if incident.status != "RESOLVED":
        raise HTTPException(409, "A resolved incident is required")
    reports = incident.recovery_evidence
    verification = reports[-1] if reports else None
    if (
        verification is None
        or verification.report_id != report_id
        or verification.kind != "recovery_verification"
        or verification.result != "passed"
        or not recovery_passed(verification.details.get("status_codes", []))
        or not any(e.endpoint == verification.details.get("endpoint") for e in incident.evidence)
    ):
        raise HTTPException(status_code=409, detail="Passing verification for this incident is required")
    require_matching_approval(db, incident, verification.recommendation_id)
    if not any(
        report.kind == "remediation_outcome" and report.result == "succeeded"
        and report.recommendation_id == verification.recommendation_id
        for report in reports[:-1]
    ):
        raise HTTPException(status_code=409, detail="Successful remediation for this recommendation is required")


@app.post("/api/v1/incidents/{incident_id}/postmortem", dependencies=[Depends(require_analyst)])
def submit_postmortem(incident_id: UUID, payload: SubmitPostmortem, db: Session = Depends(get_db)) -> IncidentOut:
    incident = lock_incident(db, incident_id, payload.expected_version)
    data = payload.postmortem
    require_resolution(db, incident, data.verification_report_id)
    if incident.postmortem is not None:
        raise HTTPException(409, "Postmortem already submitted")

    incident.postmortem = Postmortem(**data.model_dump(exclude={"actions"}), actor="local-analyst")
    for action in data.actions:
        snapshot = ActionItem(action=action.action, owner=action.owner, status="OPEN")
        incident.postmortem.actions.append(snapshot)
        item = CorrectiveAction(
            snapshot=snapshot, owner=action.owner, due_date=action.due_date, version=1, status="OPEN",
        )
        record_event(item, "local-analyst", "Created from postmortem")
        db.add(item)
    incident.version += 1
    db.flush()
    result = serialize(incident)
    db.commit()
    return result


@app.post("/api/v1/incidents/{incident_id}/close")
def close_incident(
    incident_id: UUID, payload: IncidentVersion, user: Principal = Depends(require_closer),
    db: Session = Depends(get_db),
) -> IncidentOut:
    incident = lock_incident(db, incident_id, payload.expected_version)
    if not incident.postmortem or not incident.postmortem.actions:
        raise HTTPException(409, "A postmortem with corrective actions is required")
    require_resolution(db, incident, incident.postmortem.verification_report_id)
    return transition_incident(
        db, incident_id, payload.expected_version, actor=user.actor,
        from_status="RESOLVED", to_status="CLOSED",
        invalid_state_detail="Only a resolved incident can close",
    )
