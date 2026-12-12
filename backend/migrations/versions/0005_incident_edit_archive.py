"""Add editable incident descriptions and archival timestamps."""

from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"


def upgrade() -> None:
    op.add_column("incidents", sa.Column("description", sa.Text(), nullable=True))
    op.add_column("incidents", sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.execute(sa.text("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM incidents WHERE archived_at IS NOT NULL OR description IS NOT NULL) THEN
                RAISE EXCEPTION 'Downgrade would discard incident descriptions or archival state';
            END IF;
        END $$;
    """))
    op.drop_column("incidents", "archived_at")
    op.drop_column("incidents", "description")
