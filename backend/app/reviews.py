from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from .auth import Principal, require_approver
from .database import get_db
from .incident_store import lock_incident
from .models import AuditEvent, Incident, LifecycleEvent
from .schemas import AuditEventOut, ReviewIn

router = APIRouter()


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
    ))
    if (
        approval is None
        or approval.recommendation_snapshot != incident.submitted_recommendation
        or not approval.actor
        or not approval.actor.strip()
        or approval.actor in {incident.recommendation_author, approval.recommendation_author}
    ):
        raise HTTPException(status_code=409, detail="An approval matching the current recommendation is required")


@router.post(
    "/api/incidents/{incident_id}/reviews",
    response_model=AuditEventOut,
    status_code=status.HTTP_201_CREATED,
)
def review_incident(
    incident_id: UUID, review: ReviewIn, user: Principal = Depends(require_approver),
    db: Session = Depends(get_db),
) -> AuditEvent:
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

    if user.actor == incident.recommendation_author:
        raise HTTPException(status_code=403, detail="Recommendation authors cannot review their own submission")
    if review.decision == "approved" and incident.recommendation_author is None:
        raise HTTPException(status_code=409, detail="Unknown recommendation author. Reject and resubmit before approval")

    event = AuditEvent(
        incident_id=incident.id,
        decision=review.decision,
        note=review.note.strip(),
        recommendation_id=incident.recommendation_id,
        recommendation_snapshot=incident.submitted_recommendation,
        recommendation_author=incident.recommendation_author,
        actor=user.actor,
    )
    db.add(event)
    incident.version += 1
    if review.decision == "rejected":
        db.add(LifecycleEvent(
            incident_id=incident.id,
            from_status="AWAITING_APPROVAL",
            to_status="INVESTIGATING",
            assigned_team=incident.assigned_team,
            actor=user.actor,
        ))
        incident.status = "INVESTIGATING"
        incident.recommendation_id = None
        incident.recommendation_author = None
        incident.submitted_recommendation = None
    db.commit()
    db.refresh(event)
    return event
