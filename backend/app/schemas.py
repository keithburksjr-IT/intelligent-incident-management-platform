from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints


class IncidentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    request_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    endpoint: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
    status_code: int = Field(ge=500, le=599, strict=True)
    observed_at: AwareDatetime


class IncidentVersion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1, le=2_147_483_647, strict=True)


class AssignIncident(IncidentVersion):
    team: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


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


class IncidentOut(BaseModel):
    id: UUID
    title: str
    status: str
    assigned_team: str | None
    version: int
    created_at: datetime
    evidence: list[EvidenceOut]
    recommendation: Recommendation
    recommendation_id: UUID | None
    audit_events: list[AuditEventOut]
    lifecycle_events: list[LifecycleEventOut]


class ReviewIn(IncidentVersion):
    recommendation_id: UUID
    decision: Literal["approved", "rejected"]
    note: str = Field(default="", max_length=2000)
