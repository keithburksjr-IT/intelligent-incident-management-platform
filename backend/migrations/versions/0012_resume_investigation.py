"""Permit a reasoned return to investigation after escalation."""

from alembic import op
import sqlalchemy as sa

revision = "0012"
down_revision = "0011"

PREVIOUS = """
    ('NEW', 'ASSIGNED'), ('ASSIGNED', 'INVESTIGATING'),
    ('INVESTIGATING', 'AWAITING_APPROVAL'), ('AWAITING_APPROVAL', 'INVESTIGATING'),
    ('AWAITING_APPROVAL', 'REMEDIATING'), ('REMEDIATING', 'VERIFYING'),
    ('REMEDIATING', 'ESCALATED'), ('VERIFYING', 'ESCALATED'),
    ('VERIFYING', 'RESOLVED'), ('RESOLVED', 'CLOSED')
"""
RESUME = "from_status = 'ESCALATED' AND to_status = 'INVESTIGATING'"


def replace_transitions(pairs: str) -> None:
    op.drop_constraint("ck_lifecycle_transition", "lifecycle_events", type_="check")
    op.create_check_constraint(
        "ck_lifecycle_transition", "lifecycle_events", f"(from_status, to_status) IN ({pairs})",
    )


def upgrade() -> None:
    op.add_column("lifecycle_events", sa.Column("resume_reason", sa.String(2000), nullable=True))
    replace_transitions(PREVIOUS + ", ('ESCALATED', 'INVESTIGATING')")
    op.create_check_constraint("ck_lifecycle_resume_reason", "lifecycle_events", f"""
        CASE WHEN {RESUME}
             THEN resume_reason IS NOT NULL AND resume_reason ~ '[^[:space:]]'
             ELSE resume_reason IS NULL END
    """)


def downgrade() -> None:
    db = op.get_bind()
    db.exec_driver_sql("LOCK TABLE lifecycle_events IN ACCESS EXCLUSIVE MODE")
    if db.scalar(sa.text(f"SELECT EXISTS (SELECT 1 FROM lifecycle_events WHERE {RESUME})")):
        raise RuntimeError("Downgrade would discard resume history")
    replace_transitions(PREVIOUS)
    op.drop_constraint("ck_lifecycle_resume_reason", "lifecycle_events", type_="check")
    op.drop_column("lifecycle_events", "resume_reason")
