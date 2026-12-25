from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from .actions import record_event
from .auth import Principal, require_analyst, require_closer
from .database import get_db
from .incident_store import lock_incident, serialize, transition_incident
from .models import ActionItem, CorrectiveAction, Postmortem
from .recovery import require_resolution
from .schemas import IncidentOut, IncidentVersion, SubmitPostmortem

router = APIRouter()


@router.post("/api/v1/incidents/{incident_id}/postmortem")
def submit_postmortem(
    incident_id: UUID, payload: SubmitPostmortem, user: Principal = Depends(require_analyst),
    db: Session = Depends(get_db),
) -> IncidentOut:
    incident = lock_incident(db, incident_id, payload.expected_version)
    data = payload.postmortem
    require_resolution(db, incident, data.verification_report_id)
    if incident.postmortem is not None:
        raise HTTPException(409, "Postmortem already submitted")

    incident.postmortem = Postmortem(**data.model_dump(exclude={"actions"}), actor=user.actor)
    for action in data.actions:
        snapshot = ActionItem(action=action.action, owner=action.owner, status="OPEN")
        incident.postmortem.actions.append(snapshot)
        item = CorrectiveAction(
            snapshot=snapshot, owner=action.owner, due_date=action.due_date, version=1, status="OPEN",
        )
        record_event(item, user.actor, "Created from postmortem")
        db.add(item)
    incident.version += 1
    db.flush()
    result = serialize(incident)
    db.commit()
    return result


@router.post("/api/v1/incidents/{incident_id}/close")
def close_incident(
    incident_id: UUID, payload: IncidentVersion, user: Principal = Depends(require_closer),
    db: Session = Depends(get_db),
) -> IncidentOut:
    incident = lock_incident(db, incident_id, payload.expected_version)
    if not incident.postmortem or not incident.postmortem.actions:
        raise HTTPException(409, "A postmortem with corrective actions is required")
    require_resolution(db, incident, incident.postmortem.verification_report_id)
    result = transition_incident(
        db, incident_id, payload.expected_version, actor=user.actor,
        from_status="RESOLVED", to_status="CLOSED",
        invalid_state_detail="Only a resolved incident can close",
    )
    db.commit()
    return result
