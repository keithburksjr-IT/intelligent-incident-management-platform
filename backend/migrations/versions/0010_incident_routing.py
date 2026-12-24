"""Persist routing decisions and independent SLA escalations."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0010"
down_revision = "0009"


def upgrade() -> None:
    op.create_table(
        "incident_routing",
        sa.Column("incident_id", sa.Uuid(), sa.ForeignKey("incidents.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("classification", JSONB(), nullable=False),
        sa.Column("policy_version", sa.String(30), nullable=False),
        sa.Column("priority", sa.String(2), nullable=False),
        sa.Column("team", sa.String(100), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("actor", sa.String(100), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("response_due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolution_due_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("priority IN ('P1', 'P2', 'P3', 'P4')", name="ck_routing_priority"),
        sa.CheckConstraint("resolution_due_at > response_due_at", name="ck_routing_deadlines"),
    )
    op.create_table(
        "sla_escalations",
        sa.Column("incident_id", sa.Uuid(), sa.ForeignKey("incident_routing.incident_id", ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("target", sa.String(20), primary_key=True),
        sa.Column("recipient", sa.String(100), nullable=False),
        sa.Column("actor", sa.String(100), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("target IN ('response', 'resolution')", name="ck_sla_target"),
    )


def downgrade() -> None:
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM incident_routing)")):
        raise RuntimeError("Downgrade would discard routing decisions and SLA history")
    op.drop_table("sla_escalations")
    op.drop_table("incident_routing")
