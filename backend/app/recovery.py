from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .auth import Principal, require_analyst, require_approver, require_commander
from .database import get_db
from .incident_store import lock_incident, serialize, transition_incident
from .models import Incident, LifecycleEvent, RecoveryEvidence
from .reviews import require_matching_approval
from .schemas import IncidentOut, RecommendationVersion, RecoveryReport, RecoveryVerification, RemediationOutcome, ResumeIncident

router = APIRouter()


@router.post(
    "/api/v1/incidents/{incident_id}/start-remediation",
    response_model=IncidentOut,
)
def start_remediation(
    incident_id: UUID, payload: RecommendationVersion, user: Principal = Depends(require_approver),
    db: Session = Depends(get_db),
) -> IncidentOut:
    incident = lock_incident(db, incident_id, payload.expected_version)
    if incident.status != "AWAITING_APPROVAL":
        raise HTTPException(status_code=409, detail="Only AWAITING_APPROVAL incidents can enter remediation")
    require_matching_approval(db, incident, payload.recommendation_id)

    result = transition_incident(
        db, incident_id, payload.expected_version, actor=user.actor,
        from_status="AWAITING_APPROVAL", to_status="REMEDIATING",
        invalid_state_detail="Only AWAITING_APPROVAL incidents can enter remediation",
    )
    db.commit()
    return result


@router.post("/api/v1/incidents/{incident_id}/resume")
def resume_incident(
    incident_id: UUID, payload: ResumeIncident, user: Principal = Depends(require_commander),
    db: Session = Depends(get_db),
) -> IncidentOut:
    result = transition_incident(
        db, incident_id, payload.expected_version, actor=user.actor,
        from_status="ESCALATED", to_status="INVESTIGATING", resume_reason=payload.reason,
        invalid_state_detail="Only ESCALATED incidents can resume investigation",
    )
    db.commit()
    return result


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


@router.post(
    "/api/v1/incidents/{incident_id}/remediation-outcome",
    response_model=IncidentOut,
)
def record_remediation_outcome(
    incident_id: UUID, payload: RemediationOutcome, user: Principal = Depends(require_approver),
    db: Session = Depends(get_db),
) -> IncidentOut:
    incident = lock_recovery_report(db, incident_id, payload, "REMEDIATING")
    evidence = RecoveryEvidence(
        report_id=payload.report_id,
        recommendation_id=payload.recommendation_id,
        kind="remediation_outcome",
        result=payload.outcome,
        details={"note": payload.note},
        actor=user.actor,
    )
    next_state = "VERIFYING" if payload.outcome == "succeeded" else "ESCALATED"
    return save_recovery_report(db, incident, evidence, next_state)


def recovery_passed(codes: list[int]) -> bool:
    return len(codes) == 3 and all(200 <= code < 300 for code in codes)


@router.post(
    "/api/v1/incidents/{incident_id}/verify-recovery",
    response_model=IncidentOut,
)
def verify_recovery(
    incident_id: UUID, payload: RecoveryVerification, user: Principal = Depends(require_analyst),
    db: Session = Depends(get_db),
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
        actor=user.actor,
    )
    return save_recovery_report(db, incident, evidence, next_state)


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
