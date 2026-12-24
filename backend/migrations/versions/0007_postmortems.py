"""Attach an evidence-backed postmortem and corrective actions to closure."""

from alembic import op
import sqlalchemy as sa

revision = "0007"
down_revision = "0006"


def upgrade() -> None:
    op.create_table(
        "postmortems",
        sa.Column("incident_id", sa.Uuid(), sa.ForeignKey("incidents.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("verification_report_id", sa.Uuid(), nullable=False),
        sa.Column("impact", sa.Text(), nullable=False),
        sa.Column("root_cause", sa.Text(), nullable=False),
        sa.Column("resolution", sa.Text(), nullable=False),
        sa.Column("actor", sa.String(100), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["incident_id", "verification_report_id"],
            ["recovery_evidence.incident_id", "recovery_evidence.report_id"],
            ondelete="NO ACTION", deferrable=True, initially="DEFERRED",
        ),
    )
    op.create_table(
        "postmortem_action_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("incident_id", sa.Uuid(), sa.ForeignKey("postmortems.incident_id", ondelete="CASCADE"), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("owner", sa.String(100), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
    )


def downgrade() -> None:
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM postmortems)")):
        raise RuntimeError("Downgrade would discard postmortems")
    op.drop_table("postmortem_action_items")
    op.drop_table("postmortems")
