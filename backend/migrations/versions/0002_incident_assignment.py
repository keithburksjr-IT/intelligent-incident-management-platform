"""Add the first incident lifecycle transition."""

from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"


def upgrade() -> None:
    op.add_column("incidents", sa.Column("assigned_team", sa.String(100), nullable=True))
    op.add_column("incidents", sa.Column("version", sa.Integer(), server_default="1", nullable=False))
    op.execute(sa.text("UPDATE incidents SET status = 'NEW' WHERE status = 'open'"))
    op.create_table(
        "lifecycle_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("incident_id", sa.Uuid(), sa.ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("from_status", sa.String(30), nullable=False),
        sa.Column("to_status", sa.String(30), nullable=False),
        sa.Column("assigned_team", sa.String(100), nullable=False),
        sa.Column("actor", sa.String(100), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_lifecycle_events_incident_id", "lifecycle_events", ["incident_id"])


def downgrade() -> None:
    op.drop_table("lifecycle_events")
    op.execute(sa.text("UPDATE incidents SET status = 'open' WHERE status IN ('NEW', 'ASSIGNED')"))
    op.drop_column("incidents", "version")
    op.drop_column("incidents", "assigned_team")
