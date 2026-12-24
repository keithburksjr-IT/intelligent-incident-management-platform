from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator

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


class IncidentVersion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1, le=2_147_483_647, strict=True)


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


class CorrectiveAction(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)

    action: PostmortemText
    owner: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    status: Literal["OPEN", "DONE"]


class PostmortemData(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)

    verification_report_id: UUID
    impact: PostmortemText
    root_cause: PostmortemText
    resolution: PostmortemText
    actions: list[CorrectiveAction] = Field(min_length=1, max_length=20)


class CloseIncident(IncidentVersion):
    postmortem: PostmortemData


class PostmortemOut(PostmortemData):
    actor: str
    created_at: datetime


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
    audit_events: list[AuditEventOut]
    lifecycle_events: list[LifecycleEventOut]
    recovery_evidence: list[RecoveryEvidenceOut]
    postmortem: PostmortemOut | None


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
