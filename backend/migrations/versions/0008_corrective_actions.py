"""Track work separately from the immutable postmortem snapshot."""

from alembic import op
import sqlalchemy as sa

revision = "0008"
down_revision = "0007"


def upgrade() -> None:
    op.create_table(
        "corrective_actions",
        sa.Column("id", sa.Integer(), sa.ForeignKey("postmortem_action_items.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("owner", sa.String(100), nullable=False),
        sa.Column("due_date", sa.Date()),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
    )
    op.create_table(
        "action_events",
        sa.Column("action_id", sa.Integer(), sa.ForeignKey("corrective_actions.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("version", sa.Integer(), primary_key=True),
        sa.Column("actor", sa.String(100), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("owner", sa.String(100), nullable=False),
        sa.Column("due_date", sa.Date()),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    # Historical DONE labels carry no independent verification. Keep the
    # original snapshot intact and require explicit assignment before work.
    op.execute("""
        INSERT INTO corrective_actions (id, owner, status, version)
        SELECT id, owner, 'OPEN', 1 FROM postmortem_action_items
    """)
    op.execute("""
        INSERT INTO action_events (action_id, version, actor, status, owner, note)
        SELECT id, 1, 'migration-0008', 'OPEN', owner, 'Imported snapshot: ' || status
        FROM postmortem_action_items
    """)


def downgrade() -> None:
    if op.get_bind().scalar(sa.text(
        "SELECT EXISTS (SELECT 1 FROM action_events WHERE actor <> 'migration-0008')"
    )):
        raise RuntimeError("Downgrade would discard corrective action history")
    op.drop_table("action_events")
    op.drop_table("corrective_actions")
