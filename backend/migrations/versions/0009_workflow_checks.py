"""Validate stored workflow values without rewriting application data."""

from alembic import op

revision = "0009"
down_revision = "0008"

# Freeze the supported states here so future model changes cannot alter this upgrade.
ACTION_STATUS = "status IN ('OPEN', 'IN_PROGRESS', 'PENDING_VERIFICATION', 'CLOSED')"
CHECKS = (
    ("incidents", "ck_incident_status", """
        status IN ('NEW', 'ASSIGNED', 'INVESTIGATING', 'AWAITING_APPROVAL',
                   'REMEDIATING', 'VERIFYING', 'RESOLVED', 'ESCALATED', 'CLOSED')
    """),
    ("lifecycle_events", "ck_lifecycle_transition", """
        (from_status, to_status) IN (
            ('NEW', 'ASSIGNED'), ('ASSIGNED', 'INVESTIGATING'),
            ('INVESTIGATING', 'AWAITING_APPROVAL'), ('AWAITING_APPROVAL', 'INVESTIGATING'),
            ('AWAITING_APPROVAL', 'REMEDIATING'), ('REMEDIATING', 'VERIFYING'),
            ('REMEDIATING', 'ESCALATED'), ('VERIFYING', 'ESCALATED'),
            ('VERIFYING', 'RESOLVED'), ('RESOLVED', 'CLOSED')
        )
    """),
    ("audit_events", "ck_review_decision", "decision IN ('approved', 'rejected')"),
    ("recovery_evidence", "ck_recovery_result", """
        (kind = 'remediation_outcome' AND result IN ('succeeded', 'failed')) OR
        (kind = 'recovery_verification' AND result IN ('passed', 'failed', 'inconclusive'))
    """),
    ("postmortem_action_items", "ck_snapshot_status", "status IN ('OPEN', 'DONE')"),
    ("corrective_actions", "ck_action_status", ACTION_STATUS),
    ("action_events", "ck_action_event_status", ACTION_STATUS),
)


def upgrade() -> None:
    # PostgreSQL validates historical rows and rolls back the revision on violation.
    for table, name, condition in CHECKS:
        op.create_check_constraint(name, table, condition)


def downgrade() -> None:
    for table, name, _ in reversed(CHECKS):
        op.drop_constraint(name, table, type_="check")
