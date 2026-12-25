"""Corrective work has its own version and history, independent of incident closure."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy import select, update
from sqlalchemy.orm import Session, joinedload

from .auth import Principal, principal, require_coordinator
from .database import get_db
from .models import ActionEvent, ActionItem, CorrectiveAction
from .request_validation import MAX_DB_INT
from .schemas import ActionOut, ActionStatus, AssignAction, IncidentVersion, SubmitAction, VerifyAction

ActionId = Annotated[int, Path(ge=1, le=MAX_DB_INT)]

router = APIRouter(prefix="/api/v1/corrective-actions", tags=["Corrective actions"])


def record_event(item: CorrectiveAction, actor: str, note: str) -> None:
    item.events.append(ActionEvent(
        version=item.version, actor=actor, status=item.status, owner=item.owner,
        due_date=item.due_date, note=note,
    ))


def serialize_action(item: CorrectiveAction) -> ActionOut:
    verified = item.events[-1] if item.status == "CLOSED" else None
    evidence = next((e.note for e in reversed(item.events) if e.status == "PENDING_VERIFICATION"), None)
    return ActionOut(
        id=item.id, incident_id=item.snapshot.incident_id, action=item.snapshot.action,
        owner=item.owner, due_date=item.due_date, status=item.status, version=item.version,
        completion_evidence=evidence if item.status in {"PENDING_VERIFICATION", "CLOSED"} else None,
        verified_by=verified.actor if verified else None, verified_at=verified.created_at if verified else None,
        events=item.events,
    )


@router.get("", dependencies=[Depends(principal)])
def list_actions(
    incident_id: UUID | None = None, status: ActionStatus | None = None,
    limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0, le=MAX_DB_INT),
    db: Session = Depends(get_db),
) -> list[ActionOut]:
    query = select(CorrectiveAction).options(joinedload(CorrectiveAction.events))
    if incident_id:
        query = query.where(CorrectiveAction.snapshot.has(incident_id=incident_id))
    if status:
        query = query.where(CorrectiveAction.status == status)
    page = query.order_by(CorrectiveAction.id).offset(offset).limit(limit)
    return [serialize_action(row) for row in db.scalars(page).unique()]


@router.get("/{action_id}", dependencies=[Depends(principal)])
def get_action(action_id: ActionId, db: Session = Depends(get_db)) -> ActionOut:
    item = db.get(CorrectiveAction, action_id, options=[joinedload(CorrectiveAction.events)])
    if item is None:
        raise HTTPException(404, "Action not found")
    return serialize_action(item)


def lock_action(db: Session, action_id: int, version: int, source: ActionStatus) -> CorrectiveAction:
    item = db.scalar(select(CorrectiveAction).where(
        CorrectiveAction.id == action_id,
    ).with_for_update(of=CorrectiveAction))
    if item is None:
        raise HTTPException(404, "Action not found")
    if item.version != version or item.status != source:
        raise HTTPException(409, "Stale action version or invalid source state")
    return item


def advance(
    db: Session, item: CorrectiveAction, user: Principal, target: ActionStatus, note: str,
    assignment: AssignAction | None = None,
) -> ActionOut:
    statement = update(CorrectiveAction).where(
        CorrectiveAction.id == item.id, CorrectiveAction.status == item.status,
        CorrectiveAction.version == item.version,
    ).values(status=target, version=item.version + 1)
    if assignment:
        statement = statement.values(owner=assignment.owner, due_date=assignment.due_date)
    if db.execute(statement).rowcount != 1:
        raise HTTPException(409, "Action changed")
    record_event(item, user.actor, note)
    db.flush()
    result = serialize_action(item)
    db.commit()
    return result


@router.post("/{action_id}/assign")
def assign(
    action_id: ActionId, payload: AssignAction, user: Principal = Depends(require_coordinator),
    db: Session = Depends(get_db),
) -> ActionOut:
    item = lock_action(db, action_id, payload.expected_version, "OPEN")
    if (item.owner, item.due_date) == (payload.owner, payload.due_date):
        raise HTTPException(409, "Assignment unchanged")
    return advance(db, item, user, "OPEN", "Assignment updated", payload)


def owned_action(action_id: int, version: int, source: ActionStatus, user: Principal, db: Session) -> CorrectiveAction:
    item = lock_action(db, action_id, version, source)
    if user.actor != item.owner or not user.roles.intersection({"analyst", "problem_coordinator"}):
        raise HTTPException(403, "Only the assigned owner can report work")
    if item.due_date is None:
        raise HTTPException(409, "A coordinator must assign imported work first")
    return item


@router.post("/{action_id}/start")
def start(
    action_id: ActionId, payload: IncidentVersion, user: Principal = Depends(principal), db: Session = Depends(get_db),
) -> ActionOut:
    item = owned_action(action_id, payload.expected_version, "OPEN", user, db)
    return advance(db, item, user, "IN_PROGRESS", "Work started")


@router.post("/{action_id}/submit")
def submit(
    action_id: ActionId, payload: SubmitAction, user: Principal = Depends(principal), db: Session = Depends(get_db),
) -> ActionOut:
    item = owned_action(action_id, payload.expected_version, "IN_PROGRESS", user, db)
    return advance(db, item, user, "PENDING_VERIFICATION", payload.evidence)


@router.post("/{action_id}/verify")
def verify(
    action_id: ActionId, payload: VerifyAction, user: Principal = Depends(require_coordinator),
    db: Session = Depends(get_db),
) -> ActionOut:
    item = lock_action(db, action_id, payload.expected_version, "PENDING_VERIFICATION")
    submission = item.events[-1]
    if user.actor in {item.owner, submission.actor}:
        raise HTTPException(403, "A different Problem Coordinator must verify this work")
    if submission.status != "PENDING_VERIFICATION" or submission.version != item.version or not submission.note.strip():
        raise HTTPException(409, "Current completion evidence required")
    target = "CLOSED" if payload.decision == "accepted" else "IN_PROGRESS"
    return advance(db, item, user, target, payload.note)
