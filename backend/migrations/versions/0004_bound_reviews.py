"""Bind review decisions to a submitted recommendation."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0004"
down_revision = "0003"


def upgrade() -> None:
    op.add_column("incidents", sa.Column("recommendation_id", sa.Uuid(), nullable=True))
    op.execute(sa.text(
        "UPDATE incidents SET recommendation_id = gen_random_uuid() "
        "WHERE submitted_recommendation IS NOT NULL"
    ))
    op.add_column("audit_events", sa.Column("recommendation_id", sa.Uuid(), nullable=True))
    op.add_column("audit_events", sa.Column("recommendation_snapshot", JSONB(), nullable=True))
    op.add_column("audit_events", sa.Column("actor", sa.String(100), nullable=True))
    op.create_unique_constraint("uq_audit_events_recommendation_id", "audit_events", ["recommendation_id"])


def downgrade() -> None:
    op.execute(sa.text("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM audit_events WHERE recommendation_id IS NOT NULL) THEN
                RAISE EXCEPTION 'Downgrade would discard recommendation review bindings';
            END IF;
        END $$;
    """))
    op.drop_constraint("uq_audit_events_recommendation_id", "audit_events", type_="unique")
    op.drop_column("audit_events", "actor")
    op.drop_column("audit_events", "recommendation_snapshot")
    op.drop_column("audit_events", "recommendation_id")
    op.drop_column("incidents", "recommendation_id")
