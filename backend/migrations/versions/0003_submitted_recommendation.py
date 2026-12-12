"""Store the recommendation submitted for incident approval."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0003"
down_revision = "0002"


def upgrade() -> None:
    op.add_column("incidents", sa.Column("submitted_recommendation", JSONB(), nullable=True))


def downgrade() -> None:
    op.execute(sa.text("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM incidents WHERE submitted_recommendation IS NOT NULL) THEN
                RAISE EXCEPTION 'Downgrade would discard submitted recommendations';
            END IF;
        END $$;
    """))
    op.drop_column("incidents", "submitted_recommendation")
