"""Persist an explainable assignment and calculate SLA results from lifecycle history."""

from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from . import policy
from .models import Incident, Routing, SlaEscalation
from .policy import Classification
from .schemas import RoutingOut, SlaTarget


def record_routing(incident: Incident, inputs: Classification, actor: str) -> Routing:
    team, priority, reason = policy.decide(inputs)
    response, resolution = policy.TARGETS[priority]
    incident.routing = Routing(
        classification=inputs.model_dump(), policy_version=policy.VERSION, team=team,
        priority=priority, reason=reason, actor=actor, created_at=datetime.now(timezone.utc),
        response_due_at=incident.created_at + timedelta(minutes=response),
        resolution_due_at=incident.created_at + timedelta(minutes=resolution),
    )
    return incident.routing


def target(due: datetime, completed: datetime | None, now: datetime) -> SlaTarget:
    if (completed or now) > due:
        status = "breached"
    else:
        status = "met" if completed else "pending"
    return SlaTarget(due_at=due, completed_at=completed, status=status)


def routing_view(incident: Incident, now: datetime) -> RoutingOut | None:
    route = incident.routing
    if route is None:
        return None

    def first_entry(state: str) -> datetime | None:
        return next((e.created_at for e in incident.lifecycle_events if e.to_status == state), None)

    return RoutingOut(
        classification=route.classification, policy_version=route.policy_version, team=route.team,
        priority=route.priority, reason=route.reason, actor=route.actor, created_at=route.created_at,
        response=target(route.response_due_at, first_entry("INVESTIGATING"), now),
        resolution=target(route.resolution_due_at, first_entry("RESOLVED"), now),
        escalations=route.escalations,
    )


def check_deadlines(db: Session, incident_id: UUID | None, actor: str) -> list[SlaEscalation]:
    now = datetime.now(timezone.utc)
    # Lock in stable order before loading history so concurrent sweeps and
    # lifecycle writes agree on which deadlines have already been handled.
    candidates = (
        select(Incident).join(Incident.routing)
        .where(Incident.archived_at.is_(None), Routing.response_due_at < now)
        .order_by(Incident.id).with_for_update(of=Incident)
        .options(selectinload(Incident.lifecycle_events), selectinload(Incident.routing).selectinload(Routing.escalations))
    )
    if incident_id is not None:
        candidates = candidates.where(Incident.id == incident_id)
    added = []
    for incident in db.scalars(candidates):
        view = routing_view(incident, now)
        existing = {event.target for event in view.escalations}
        for name, result in (("response", view.response), ("resolution", view.resolution)):
            if result.status == "breached" and name not in existing:
                event = SlaEscalation(
                    target=name, actor=actor, recipient="Incident Commander", created_at=now,
                )
                incident.routing.escalations.append(event)
                added.append(event)
    db.commit()
    return added
