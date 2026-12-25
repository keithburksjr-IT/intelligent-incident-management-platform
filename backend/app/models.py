import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, ForeignKeyConstraint, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


class Incident(Base):
    __tablename__ = "incidents"
    __table_args__ = (
        CheckConstraint("""
            status IN ('NEW', 'ASSIGNED', 'INVESTIGATING', 'AWAITING_APPROVAL',
                       'REMEDIATING', 'VERIFYING', 'RESOLVED', 'ESCALATED', 'CLOSED')
        """, name="ck_incident_status"),
        CheckConstraint(
            "recommendation_author IS NULL OR (recommendation_id IS NOT NULL AND recommendation_author ~ '[^[:space:]]')",
            name="ck_incident_recommendation_author",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    title: Mapped[str] = mapped_column(String(200))
    description = mapped_column(Text(), nullable=True)
    archived_at = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="NEW")
    assigned_team = mapped_column(String(100), nullable=True)
    submitted_recommendation = mapped_column(JSONB(none_as_null=True), nullable=True)
    recommendation_id = mapped_column(UUID(as_uuid=True), nullable=True)
    recommendation_author = mapped_column(String(100), nullable=True)
    version: Mapped[int] = mapped_column(Integer, server_default="1")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    evidence: Mapped[list["Evidence"]] = relationship(back_populates="incident", cascade="all, delete-orphan")
    audit_events: Mapped[list["AuditEvent"]] = relationship(back_populates="incident", cascade="all, delete-orphan")
    lifecycle_events: Mapped[list["LifecycleEvent"]] = relationship(
        cascade="all, delete-orphan", order_by="LifecycleEvent.id",
    )
    recovery_evidence: Mapped[list["RecoveryEvidence"]] = relationship(
        cascade="all, delete-orphan", order_by="RecoveryEvidence.id",
    )
    postmortem: Mapped["Postmortem | None"] = relationship(cascade="all, delete-orphan")
    routing: Mapped["Routing | None"] = relationship(cascade="all, delete-orphan")


class Routing(Base):
    __tablename__ = "incident_routing"
    __table_args__ = (
        CheckConstraint("priority IN ('P1', 'P2', 'P3', 'P4')", name="ck_routing_priority"),
        CheckConstraint("resolution_due_at > response_due_at", name="ck_routing_deadlines"),
    )

    incident_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"), primary_key=True)
    classification: Mapped[dict] = mapped_column(JSONB())
    policy_version: Mapped[str] = mapped_column(String(30))
    priority: Mapped[str] = mapped_column(String(2))
    team: Mapped[str] = mapped_column(String(100))
    reason: Mapped[str] = mapped_column(Text)
    actor: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    response_due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    resolution_due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    escalations: Mapped[list["SlaEscalation"]] = relationship(
        cascade="all, delete-orphan", order_by="SlaEscalation.target.desc()",
    )


class SlaEscalation(Base):
    __tablename__ = "sla_escalations"
    __table_args__ = (CheckConstraint("target IN ('response', 'resolution')", name="ck_sla_target"),)

    incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("incident_routing.incident_id", ondelete="CASCADE"), primary_key=True,
    )
    target: Mapped[str] = mapped_column(String(20), primary_key=True)
    recipient: Mapped[str] = mapped_column(String(100))
    actor: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Postmortem(Base):
    __tablename__ = "postmortems"
    __table_args__ = (
        ForeignKeyConstraint(
            ["incident_id", "verification_report_id"],
            ["recovery_evidence.incident_id", "recovery_evidence.report_id"],
            ondelete="NO ACTION", deferrable=True, initially="DEFERRED",
        ),
    )

    incident_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"), primary_key=True)
    verification_report_id: Mapped[uuid.UUID]
    impact: Mapped[str] = mapped_column(Text)
    root_cause: Mapped[str] = mapped_column(Text)
    resolution: Mapped[str] = mapped_column(Text)
    actor: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    actions: Mapped[list["ActionItem"]] = relationship(cascade="all, delete-orphan", order_by="ActionItem.id")


class ActionItem(Base):
    __tablename__ = "postmortem_action_items"
    __table_args__ = (
        CheckConstraint("status IN ('OPEN', 'DONE')", name="ck_snapshot_status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    incident_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("postmortems.incident_id", ondelete="CASCADE"))
    action: Mapped[str] = mapped_column(Text)
    owner: Mapped[str] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(10))


class CorrectiveAction(Base):
    __tablename__ = "corrective_actions"
    __table_args__ = (
        CheckConstraint("status IN ('OPEN', 'IN_PROGRESS', 'PENDING_VERIFICATION', 'CLOSED')", name="ck_action_status"),
    )

    id: Mapped[int] = mapped_column(ForeignKey("postmortem_action_items.id", ondelete="CASCADE"), primary_key=True)
    snapshot: Mapped[ActionItem] = relationship(lazy="joined")
    owner: Mapped[str] = mapped_column(String(100))
    due_date = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(30))
    version: Mapped[int]
    events: Mapped[list["ActionEvent"]] = relationship(order_by="ActionEvent.version", cascade="all, delete-orphan")


class ActionEvent(Base):
    __tablename__ = "action_events"
    __table_args__ = (
        CheckConstraint("status IN ('OPEN', 'IN_PROGRESS', 'PENDING_VERIFICATION', 'CLOSED')", name="ck_action_event_status"),
    )

    action_id: Mapped[int] = mapped_column(ForeignKey("corrective_actions.id", ondelete="CASCADE"), primary_key=True)
    version: Mapped[int] = mapped_column(primary_key=True)
    actor: Mapped[str] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(30))
    owner: Mapped[str] = mapped_column(String(100))
    due_date = mapped_column(Date, nullable=True)
    note: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class RecoveryEvidence(Base):
    __tablename__ = "recovery_evidence"
    __table_args__ = (
        CheckConstraint("""
            (kind = 'remediation_outcome' AND result IN ('succeeded', 'failed')) OR
            (kind = 'recovery_verification' AND result IN ('passed', 'failed', 'inconclusive'))
        """, name="ck_recovery_result"),
        UniqueConstraint("incident_id", "report_id", name="uq_recovery_evidence_incident_report"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    incident_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"))
    report_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    recommendation_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    kind: Mapped[str] = mapped_column(String(30))
    result: Mapped[str] = mapped_column(String(30))
    details: Mapped[dict] = mapped_column(JSONB())
    actor: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class LifecycleEvent(Base):
    __tablename__ = "lifecycle_events"
    __table_args__ = (
        CheckConstraint("""
            (from_status, to_status) IN (
                ('NEW', 'ASSIGNED'), ('ASSIGNED', 'INVESTIGATING'),
                ('INVESTIGATING', 'AWAITING_APPROVAL'), ('AWAITING_APPROVAL', 'INVESTIGATING'),
                ('AWAITING_APPROVAL', 'REMEDIATING'), ('REMEDIATING', 'VERIFYING'),
                ('REMEDIATING', 'ESCALATED'), ('VERIFYING', 'ESCALATED'),
                ('VERIFYING', 'RESOLVED'), ('RESOLVED', 'CLOSED'),
                ('ESCALATED', 'INVESTIGATING')
            )
        """, name="ck_lifecycle_transition"),
        CheckConstraint("""
            CASE WHEN from_status = 'ESCALATED' AND to_status = 'INVESTIGATING'
                 THEN resume_reason IS NOT NULL AND resume_reason ~ '[^[:space:]]'
                 ELSE resume_reason IS NULL END
        """, name="ck_lifecycle_resume_reason"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    incident_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"), index=True)
    from_status: Mapped[str] = mapped_column(String(30))
    to_status: Mapped[str] = mapped_column(String(30))
    assigned_team: Mapped[str] = mapped_column(String(100))
    resume_reason = mapped_column(String(2000), nullable=True)
    actor: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Evidence(Base):
    __tablename__ = "evidence"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    incident_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"), index=True)
    request_id: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    endpoint: Mapped[str] = mapped_column(String(300))
    status_code: Mapped[int] = mapped_column(Integer)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    incident: Mapped[Incident] = relationship(back_populates="evidence")


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        CheckConstraint("decision IN ('approved', 'rejected')", name="ck_review_decision"),
        UniqueConstraint("recommendation_id", name="uq_audit_events_recommendation_id"),
        CheckConstraint(
            "recommendation_author IS NULL OR (recommendation_id IS NOT NULL AND recommendation_author ~ '[^[:space:]]')",
            name="ck_audit_event_recommendation_author",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    incident_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"), index=True)
    event_type: Mapped[str] = mapped_column(String(50), default="triage_reviewed")
    decision: Mapped[str] = mapped_column(String(20))
    note: Mapped[str] = mapped_column(Text, default="")
    recommendation_id = mapped_column(UUID(as_uuid=True), nullable=True)
    recommendation_author = mapped_column(String(100), nullable=True)
    recommendation_snapshot = mapped_column(JSONB(none_as_null=True), nullable=True)
    actor = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    incident: Mapped[Incident] = relationship(back_populates="audit_events")
