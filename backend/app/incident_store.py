from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session, selectinload

from .models import Incident, LifecycleEvent, Postmortem, Routing
from .routing import routing_view
from .schemas import IncidentOut, Recommendation


DEMO_RECOMMENDATION = Recommendation(
    summary="Inspect the failing endpoint logs using the request ID, then reproduce the request in a safe environment.",
    runbook_excerpt=(
        "For an HTTP 500, correlate logs by request ID to isolate the exception and affected code path. "
        "Reproduce safely, correct the underlying fault, and verify the endpoint returns its expected response "
        "without creating new 500 events."
    ),
)


def active_incidents():
    return select(Incident).where(Incident.archived_at.is_(None))


def incident_query():
    return active_incidents().options(
        selectinload(Incident.evidence),
        selectinload(Incident.routing).selectinload(Routing.escalations),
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
            "recommendation_author": incident.recommendation_author,
            "audit_events": incident.audit_events,
            "lifecycle_events": incident.lifecycle_events,
            "recovery_evidence": incident.recovery_evidence,
            "postmortem": incident.postmortem,
            "routing": routing_view(incident, datetime.now(timezone.utc)),
        }
    )


def lock_incident(db: Session, incident_id: UUID, expected_version: int) -> Incident:
    incident = db.scalar(active_incidents().where(Incident.id == incident_id).with_for_update())
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    if incident.version != expected_version:
        raise HTTPException(status_code=409, detail="Incident version is stale")
    return incident


def transition_incident(
    db: Session,
    incident_id: UUID,
    expected_version: int,
    *,
    from_status: str,
    to_status: str,
    invalid_state_detail: str,
    actor: str,
    team: str | None = None,
    recommendation: Recommendation | None = None,
    resume_reason: str | None = None,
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
    if (from_status, to_status) == ("ESCALATED", "INVESTIGATING"):
        statement = statement.values(
            submitted_recommendation=None, recommendation_id=None, recommendation_author=None,
        )
    elif recommendation is not None:
        statement = statement.values(
            submitted_recommendation=recommendation.model_dump(),
            recommendation_id=uuid4(),
            recommendation_author=actor,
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
        resume_reason=resume_reason,
    ))
    incident = db.scalars(incident_query().where(Incident.id == updated.id)).one()
    return serialize(incident)
