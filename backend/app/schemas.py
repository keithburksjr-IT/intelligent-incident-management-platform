from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

from .policy import Classification


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def validate_due_date(value: date) -> date:
    if value < utc_now().date():
        raise ValueError("Due date must be UTC today or later")
    return value


IncidentTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
IncidentDescription = Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)]


class IncidentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: IncidentTitle
    description: IncidentDescription | None = None
    request_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    endpoint: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
    status_code: int = Field(ge=500, le=599, strict=True)
    observed_at: AwareDatetime
    classification: Classification | None = None

    @field_validator("observed_at")
    @classmethod
    def validate_observed_at(cls, value: datetime) -> datetime:
        try:
            normalized = value.astimezone(timezone.utc)
        except (OverflowError, ValueError) as exc:
            raise ValueError("Observed time is outside the supported UTC range") from exc
        earliest = datetime(1970, 1, 1, tzinfo=timezone.utc)
        if not earliest <= normalized <= utc_now() + timedelta(minutes=5):
            raise ValueError("Observed time must be between the Unix epoch and UTC now plus five minutes")
        return normalized


class IncidentVersion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1, le=2_147_483_647, strict=True)


class ResumeIncident(IncidentVersion):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class AssignIncident(IncidentVersion):
    team: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class ReplaceIncident(IncidentVersion):
    title: IncidentTitle
    description: IncidentDescription | None


class PatchIncident(IncidentVersion):
    title: IncidentTitle | None = None
    description: IncidentDescription | None = None

    @model_validator(mode="after")
    def validate_edits(self) -> "PatchIncident":
        if not self.model_fields_set.intersection({"title", "description"}):
            raise ValueError("Provide at least one editable incident field")
        if "title" in self.model_fields_set and self.title is None:
            raise ValueError("Incident title cannot be null")
        return self


class LifecycleEventOut(BaseModel):
    resume_reason: str | None
    from_status: str
    to_status: str
    assigned_team: str
    actor: str
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


class EvidenceOut(BaseModel):
    request_id: str
    endpoint: str
    status_code: int
    observed_at: datetime
    model_config = ConfigDict(from_attributes=True)


class Recommendation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    runbook_excerpt: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


class AuditEventOut(BaseModel):
    id: int
    event_type: str
    decision: str
    note: str
    recommendation_id: UUID | None
    recommendation_author: str | None
    recommendation_snapshot: Recommendation | None
    actor: str | None
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


class SubmitRecommendation(IncidentVersion):
    recommendation: Recommendation


class RecoveryEvidenceOut(BaseModel):
    report_id: UUID
    recommendation_id: UUID
    kind: str
    result: str
    details: dict
    actor: str
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


PostmortemText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


ActionOwner = Literal["local-analyst", "local-coordinator", "local-coordinator-2"]
ActionStatus = Literal["OPEN", "IN_PROGRESS", "PENDING_VERIFICATION", "CLOSED"]


class NewAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: PostmortemText
    owner: ActionOwner
    due_date: Annotated[date, AfterValidator(validate_due_date)]


class ActionSnapshot(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    action: str
    owner: str
    status: str


class PostmortemFields(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)

    verification_report_id: UUID
    impact: PostmortemText
    root_cause: PostmortemText
    resolution: PostmortemText


class PostmortemData(PostmortemFields):
    actions: list[NewAction] = Field(min_length=1, max_length=20)


class SubmitPostmortem(IncidentVersion):
    postmortem: PostmortemData


class PostmortemOut(PostmortemFields):
    actions: list[ActionSnapshot]
    actor: str
    created_at: datetime


class AssignAction(IncidentVersion):
    owner: ActionOwner
    due_date: Annotated[date, AfterValidator(validate_due_date)]


class SubmitAction(IncidentVersion):
    evidence: PostmortemText


class VerifyAction(IncidentVersion):
    decision: Literal["accepted", "rejected"]
    note: PostmortemText


class ActionEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    version: int
    actor: str
    status: ActionStatus
    owner: str
    due_date: date | None
    note: str
    created_at: datetime


class ActionOut(BaseModel):
    id: int
    incident_id: UUID
    action: str
    owner: str
    due_date: date | None
    status: ActionStatus
    version: int
    completion_evidence: str | None
    verified_by: str | None
    verified_at: datetime | None
    events: list[ActionEventOut]


class RouteIncident(IncidentVersion):
    classification: Classification


class SlaTarget(BaseModel):
    due_at: datetime
    completed_at: datetime | None
    status: Literal["pending", "met", "breached"]


class EscalationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    incident_id: UUID
    target: Literal["response", "resolution"]
    recipient: str
    actor: str
    created_at: datetime


class RoutingOut(BaseModel):
    # Historical inputs must remain readable even when the policy changes.
    classification: dict[str, str | None]
    policy_version: str
    team: str
    priority: str
    reason: str
    actor: str
    created_at: datetime
    response: SlaTarget
    resolution: SlaTarget
    escalations: list[EscalationOut]


class IncidentOut(BaseModel):
    id: UUID
    title: str
    description: str | None
    status: str
    assigned_team: str | None
    version: int
    created_at: datetime
    evidence: list[EvidenceOut]
    recommendation: Recommendation
    recommendation_id: UUID | None
    recommendation_author: str | None
    audit_events: list[AuditEventOut]
    lifecycle_events: list[LifecycleEventOut]
    recovery_evidence: list[RecoveryEvidenceOut]
    postmortem: PostmortemOut | None
    routing: RoutingOut | None


class RecommendationVersion(IncidentVersion):
    recommendation_id: UUID


class ReviewIn(RecommendationVersion):
    decision: Literal["approved", "rejected"]
    note: str = Field(default="", max_length=2000)


class RecoveryReport(RecommendationVersion):
    report_id: UUID


class RemediationOutcome(RecoveryReport):
    outcome: Literal["succeeded", "failed"]
    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class RecoveryVerification(RecoveryReport):
    endpoint: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
    status_codes: list[Annotated[int, Field(ge=100, le=599, strict=True)]] = Field(min_length=1, max_length=3)
