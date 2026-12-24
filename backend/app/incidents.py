from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .auth import local_role, require_analyst
from .database import get_db
from .incident_store import incident_query, load_incident, lock_incident, serialize, transition_incident
from .models import Evidence, Incident
from .schemas import (
    AssignIncident, IncidentCreate, IncidentOut, IncidentVersion, PatchIncident,
    ReplaceIncident, SubmitRecommendation,
)

router = APIRouter()


@router.post(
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


@router.get("/api/v1/incidents", response_model=list[IncidentOut], dependencies=[Depends(local_role)])
def list_incidents(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[IncidentOut]:
    query = incident_query().order_by(Incident.created_at.desc(), Incident.id.desc())
    return [serialize(incident) for incident in db.scalars(query.offset(offset).limit(limit))]


@router.get("/api/v1/incidents/{incident_id}", response_model=IncidentOut, dependencies=[Depends(local_role)])
def get_incident(incident_id: UUID, db: Session = Depends(get_db)) -> IncidentOut:
    incident = load_incident(db, incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    return serialize(incident)


@router.get("/api/incidents/latest", response_model=IncidentOut, dependencies=[Depends(local_role)])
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


@router.post(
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


@router.post(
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
