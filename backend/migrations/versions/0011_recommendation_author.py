"""Preserve the authenticated recommendation author and decision attribution."""

from alembic import op
import sqlalchemy as sa

revision = "0011"
down_revision = "0010"

TABLES = (
    ("incidents", "ck_incident_recommendation_author"),
    ("audit_events", "ck_audit_event_recommendation_author"),
)
AUTHOR_CHECK = "recommendation_author IS NULL OR (recommendation_id IS NOT NULL AND recommendation_author ~ '[^[:space:]]')"


def upgrade() -> None:
    for table, constraint in TABLES:
        op.add_column(table, sa.Column("recommendation_author", sa.String(100), nullable=True))
        op.create_check_constraint(constraint, table, AUTHOR_CHECK)


def downgrade() -> None:
    db = op.get_bind()
    # Prevent a concurrent writer from adding authors after the guard.
    db.exec_driver_sql("LOCK TABLE incidents, audit_events IN ACCESS EXCLUSIVE MODE")
    for table, _ in TABLES:
        if db.scalar(sa.text(f"SELECT EXISTS (SELECT 1 FROM {table} WHERE recommendation_author IS NOT NULL)")):
            raise RuntimeError("Downgrade would discard recommendation author history")
    for table, constraint in reversed(TABLES):
        op.drop_constraint(constraint, table, type_="check")
        op.drop_column(table, "recommendation_author")
