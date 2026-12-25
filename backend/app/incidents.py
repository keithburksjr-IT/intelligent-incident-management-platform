from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import policy
from .auth import Principal, principal, require_analyst
from .database import get_db
from .incident_store import incident_query, load_incident, lock_incident, serialize, transition_incident
from .models import Evidence, Incident, SlaEscalation
from .routing import check_deadlines, record_routing
from .request_validation import MAX_DB_INT
from .schemas import (
    AssignIncident, EscalationOut, IncidentCreate, IncidentOut, IncidentVersion, PatchIncident,
    ReplaceIncident, RouteIncident, SubmitRecommendation,
)

router = APIRouter()


@router.post(
    "/api/v1/incidents",
    response_model=IncidentOut,
    status_code=status.HTTP_201_CREATED,
)
def create_incident(
    payload: IncidentCreate, user: Principal = Depends(require_analyst),
    db: Session = Depends(get_db),
) -> IncidentOut:
    incident = Incident(
        title=payload.title, description=payload.description, created_at=datetime.now(timezone.utc),
    )
    incident.evidence.append(
        Evidence(**payload.model_dump(exclude={"title", "description", "classification"}))
    )
    db.add(incident)
    try:
        db.flush()
        if payload.classification:
            result = route_new(db, incident, payload.classification, user)
        else:
            result = serialize(incident)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if getattr(getattr(exc.orig, "diag", None), "constraint_name", None) == "ix_evidence_request_id":
            raise HTTPException(status_code=409, detail="Request ID already exists") from exc
        raise
    return result


@router.get("/api/v1/incidents", response_model=list[IncidentOut], dependencies=[Depends(principal)])
def list_incidents(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=MAX_DB_INT),
    db: Session = Depends(get_db),
) -> list[IncidentOut]:
    query = incident_query().order_by(Incident.created_at.desc(), Incident.id.desc())
    return [serialize(incident) for incident in db.scalars(query.offset(offset).limit(limit))]


@router.get("/api/v1/incidents/{incident_id}", response_model=IncidentOut, dependencies=[Depends(principal)])
def get_incident(incident_id: UUID, db: Session = Depends(get_db)) -> IncidentOut:
    incident = load_incident(db, incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    return serialize(incident)


@router.get("/api/incidents/latest", response_model=IncidentOut, dependencies=[Depends(principal)])
def latest_incident(db: Session = Depends(get_db)) -> IncidentOut:
    incident = load_incident(db)
    if not incident:
        raise HTTPException(status_code=404, detail="No incident found. Run the seed command first.")
    return serialize(incident)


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


@router.put("/api/v1/incidents/{incident_id}", response_model=IncidentOut, dependencies=[Depends(require_analyst)])
def replace_incident(
    incident_id: UUID, payload: ReplaceIncident, db: Session = Depends(get_db),
) -> IncidentOut:
    return edit_incident(db, incident_id, payload)


@router.patch("/api/v1/incidents/{incident_id}", response_model=IncidentOut, dependencies=[Depends(require_analyst)])
def patch_incident(
    incident_id: UUID, payload: PatchIncident, db: Session = Depends(get_db),
) -> IncidentOut:
    return edit_incident(db, incident_id, payload)


@router.delete(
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


@router.post(
    "/api/v1/incidents/{incident_id}/assign",
    response_model=IncidentOut,
)
def assign_incident(
    incident_id: UUID, assignment: AssignIncident, user: Principal = Depends(require_analyst),
    db: Session = Depends(get_db),
) -> IncidentOut:
    result = transition_incident(
        db, incident_id, assignment.expected_version, actor=user.actor,
        from_status="NEW",
        to_status="ASSIGNED",
        invalid_state_detail="Only NEW incidents can be assigned",
        team=assignment.team,
    )
    db.commit()
    return result


@router.post(
    "/api/v1/incidents/{incident_id}/investigate",
    response_model=IncidentOut,
)
def start_investigation(
    incident_id: UUID, payload: IncidentVersion, user: Principal = Depends(require_analyst),
    db: Session = Depends(get_db),
) -> IncidentOut:
    result = transition_incident(
        db, incident_id, payload.expected_version, actor=user.actor,
        from_status="ASSIGNED",
        to_status="INVESTIGATING",
        invalid_state_detail="Only ASSIGNED incidents can enter investigation",
    )
    db.commit()
    return result


@router.post(
    "/api/v1/incidents/{incident_id}/submit-for-approval",
    response_model=IncidentOut,
)
def submit_for_approval(
    incident_id: UUID, payload: SubmitRecommendation, user: Principal = Depends(require_analyst),
    db: Session = Depends(get_db),
) -> IncidentOut:
    result = transition_incident(
        db, incident_id, payload.expected_version, actor=user.actor,
        from_status="INVESTIGATING",
        to_status="AWAITING_APPROVAL",
        invalid_state_detail="Only INVESTIGATING incidents can be submitted for approval",
        recommendation=payload.recommendation,
    )
    db.commit()
    return result


@router.get("/api/v1/routing-policy", dependencies=[Depends(principal)])
def routing_policy() -> dict:
    return {
        "version": policy.VERSION, "teams": policy.TEAMS, "subcategories": policy.SUBCATEGORIES,
        "security_indicators": policy.INDICATORS, "minimum_p2": sorted(policy.HIGH_RISK),
        "impact_by_urgency": policy.MATRIX,
        "targets_minutes": {
            p: {"response": values[0], "resolution": values[1]} for p, values in policy.TARGETS.items()
        },
    }


def route_new(db: Session, incident: Incident, classification: policy.Classification, user: Principal) -> IncidentOut:
    if incident.status != "NEW":
        raise HTTPException(409, "Only NEW incidents can be classified and routed")
    routing = record_routing(incident, classification, user.actor)
    return transition_incident(
        db, incident.id, incident.version, actor=user.actor, from_status="NEW", to_status="ASSIGNED",
        team=routing.team, invalid_state_detail="Only NEW incidents can be classified and routed",
    )


@router.post("/api/v1/incidents/{incident_id}/route")
def route_incident(
    incident_id: UUID, payload: RouteIncident, user: Principal = Depends(require_analyst),
    db: Session = Depends(get_db),
) -> IncidentOut:
    incident = lock_incident(db, incident_id, payload.expected_version)
    result = route_new(db, incident, payload.classification, user)
    db.commit()
    return result


@router.post("/api/v1/sla/check")
def check_sla(
    incident_id: UUID | None = None, user: Principal = Depends(require_analyst), db: Session = Depends(get_db),
) -> list[EscalationOut]:
    return check_deadlines(db, incident_id, user.actor)


@router.get("/api/v1/sla/escalations", dependencies=[Depends(principal)])
def list_escalations(
    limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0, le=MAX_DB_INT), db: Session = Depends(get_db),
) -> list[EscalationOut]:
    query = select(SlaEscalation).order_by(
        SlaEscalation.created_at.desc(), SlaEscalation.incident_id, SlaEscalation.target,
    )
    return list(db.scalars(query.limit(limit).offset(offset)))
