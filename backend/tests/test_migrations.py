"""Exercise real revisions in a throwaway schema, never downgrade the API schema."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from queue import Queue
from time import monotonic, sleep
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.database import engine


@pytest.fixture
def migration():
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    schema = f"migration_{uuid4().hex}"
    with engine.connect() as db:
        # Schema creation, SET LOCAL and all Alembic DDL roll back on close.
        db.exec_driver_sql(f"CREATE SCHEMA {schema}")
        db.exec_driver_sql(f"SET LOCAL search_path TO {schema}")
        assert db.scalar(text("SELECT current_schema()")) == schema
        config.attributes["connection"] = db
        yield config, db


def snapshot(db):
    tables = (
        "incidents", "evidence", "audit_events", "lifecycle_events", "recovery_evidence",
        "postmortems", "postmortem_action_items", "corrective_actions", "action_events",
    )
    return {table: db.exec_driver_sql(f"SELECT * FROM {table} ORDER BY 1, 2").all() for table in tables}


def test_historical_upgrade_checks_and_rollback(migration):
    config, db = migration
    command.upgrade(config, "0007")
    # Use the old schema directly. Current ORM models can require newer columns.
    db.exec_driver_sql("""
        INSERT INTO incidents (id, title, status, created_at, assigned_team, recommendation_id,
                               submitted_recommendation, version)
        VALUES (gen_random_uuid(), 'Synthetic checkout', 'CLOSED', now(), 'Checkout',
                gen_random_uuid(), '{"summary":"Check fixture"}', 9);
        INSERT INTO evidence (incident_id, request_id, endpoint, status_code, observed_at)
        SELECT id, 'test-migration', '/checkout', 500, now() FROM incidents;
        INSERT INTO audit_events (incident_id, event_type, decision, note, recommendation_id,
                                  recommendation_snapshot, actor)
        SELECT id, 'triage_reviewed', 'approved', 'Synthetic', recommendation_id,
               submitted_recommendation, 'local-approver' FROM incidents;
        INSERT INTO lifecycle_events (incident_id, from_status, to_status, assigned_team, actor)
        SELECT id, 'RESOLVED', 'CLOSED', assigned_team, 'local-analyst' FROM incidents;
        INSERT INTO recovery_evidence (incident_id, recommendation_id, report_id, kind, result, details, actor)
        SELECT id, recommendation_id, gen_random_uuid(), 'recovery_verification', 'passed',
               '{"endpoint":"/checkout","status_codes":[200,200,200]}', 'local-analyst' FROM incidents;
        INSERT INTO postmortems (incident_id, verification_report_id, impact, root_cause, resolution, actor)
        SELECT incident_id, report_id, 'Checkout down', 'Fixture', 'Corrected', actor FROM recovery_evidence;
        INSERT INTO postmortem_action_items (incident_id, action, owner, status)
        SELECT id, 'Check fixture', 'Checkout', 'DONE' FROM incidents;
        SET CONSTRAINTS ALL IMMEDIATE
    """)
    command.upgrade(config, "0008")
    assert db.scalar(text("SELECT status FROM postmortem_action_items")) == "DONE"
    assert db.scalar(text("SELECT status FROM corrective_actions")) == "OPEN"
    assert db.scalar(text("SELECT note FROM action_events")) == "Imported snapshot: DONE"
    db.exec_driver_sql("""
        UPDATE corrective_actions SET version = 2, owner = 'local-analyst', due_date = CURRENT_DATE;
        INSERT INTO action_events (action_id, version, actor, status, owner, due_date, note)
        SELECT id, version, 'local-coordinator', status, owner, due_date, 'Assigned' FROM corrective_actions
    """)
    before = snapshot(db)
    command.upgrade(config, "0009")
    assert snapshot(db) == before

    invalid = {
        "ck_incident_status": "UPDATE incidents SET status='INVALID'",
        "ck_lifecycle_transition": "UPDATE lifecycle_events SET from_status='VERIFYING'",
        "ck_review_decision": "UPDATE audit_events SET decision='pending'",
        "ck_recovery_result": "UPDATE recovery_evidence SET result='succeeded'",
        "ck_snapshot_status": "UPDATE postmortem_action_items SET status='CLOSED'",
        "ck_action_status": "UPDATE corrective_actions SET status='DONE'",
        "ck_action_event_status": "UPDATE action_events SET status='RESOLVED'",
    }
    for name, statement in invalid.items():
        with pytest.raises(IntegrityError) as failure, db.begin_nested():
            db.exec_driver_sql(statement)
        assert failure.value.orig.diag.constraint_name == name
    assert snapshot(db) == before

    command.downgrade(config, "0008")
    assert snapshot(db) == before
    with pytest.raises(RuntimeError, match="discard corrective action history"), db.begin_nested():
        command.downgrade(config, "0007")
    assert snapshot(db) == before
    command.upgrade(config, "0010")
    assert snapshot(db) == before
    command.upgrade(config, "head")
    upgraded = snapshot_without_author(db)
    assert upgraded["lifecycle_events"] == [(*row, None) for row in before["lifecycle_events"]]
    upgraded["lifecycle_events"] = [row[:-1] for row in upgraded["lifecycle_events"]]
    assert upgraded == before


def test_invalid_history_aborts_entire_upgrade(migration):
    config, db = migration
    command.upgrade(config, "0008")
    db.exec_driver_sql("""
        INSERT INTO incidents (id, title, status, created_at)
        VALUES (gen_random_uuid(), 'Synthetic invalid history', 'NEW', now());
        INSERT INTO audit_events (incident_id, event_type, decision, note)
        SELECT id, 'triage_reviewed', 'unknown', 'Retain original' FROM incidents
    """)
    before = snapshot(db)
    with pytest.raises(IntegrityError, match="ck_review_decision"), db.begin_nested():
        command.upgrade(config, "0009")
    assert db.scalar(text("SELECT version_num FROM alembic_version")) == "0008"
    assert snapshot(db) == before
    # The earlier incident check must also have rolled back.
    db.exec_driver_sql("UPDATE incidents SET status='UNCONSTRAINED'")


def test_routing_upgrade_and_downgrade_guard(migration):
    config, db = migration
    command.upgrade(config, "0009")
    db.exec_driver_sql("""
        INSERT INTO incidents (id, title, status, created_at, assigned_team, version)
        VALUES (gen_random_uuid(), 'Existing manual incident', 'ASSIGNED', now(), 'Legacy', 2);
        INSERT INTO lifecycle_events (incident_id, from_status, to_status, assigned_team, actor)
        SELECT id, 'NEW', 'ASSIGNED', assigned_team, 'local-analyst' FROM incidents
    """)
    before = snapshot(db)
    command.upgrade(config, "0010")
    assert snapshot(db) == before
    assert db.scalar(text("SELECT count(*) FROM incident_routing")) == 0
    command.downgrade(config, "0009")
    assert snapshot(db) == before
    command.upgrade(config, "0010")
    db.exec_driver_sql("""
        INSERT INTO incident_routing (incident_id, classification, policy_version, priority, team,
                                      reason, actor, created_at, response_due_at, resolution_due_at)
        SELECT id, '{}', '1.0', 'P1', assigned_team, 'Fixture', 'local-analyst', now(),
               now() + interval '15 minutes', now() + interval '4 hours' FROM incidents
    """)
    with pytest.raises(RuntimeError, match="discard routing decisions"), db.begin_nested():
        command.downgrade(config, "0009")
    assert db.scalar(text("SELECT priority FROM incident_routing")) == "P1"
    assert snapshot(db) == before


def snapshot_without_author(db):
    result = snapshot(db)
    # 0011 adds one nullable column to each existing table. Preserve the
    # exact pre-upgrade values and verify that all historical authors stay null.
    for table in ("incidents", "audit_events"):
        assert all(row[-1] is None for row in result[table])
        result[table] = [tuple(row[:-1]) for row in result[table]]
    return {key: [tuple(row) for row in rows] for key, rows in result.items()}


def test_author_upgrade_constraints_and_downgrade(migration):
    config, db = migration
    command.upgrade(config, "0010")
    db.exec_driver_sql("""
        INSERT INTO incidents (id, title, status, created_at, assigned_team, recommendation_id,
                               submitted_recommendation, version)
        SELECT gen_random_uuid(), label, state, now(), 'Checkout',
               gen_random_uuid(), '{"summary":"Legacy","runbook_excerpt":"Inspect fixture"}', 5
        FROM (VALUES ('pending','AWAITING_APPROVAL'), ('approved','AWAITING_APPROVAL'),
                     ('in progress','REMEDIATING'), ('closed','CLOSED')) AS examples(label,state);
        INSERT INTO audit_events (incident_id, event_type, decision, note, recommendation_id,
                                  recommendation_snapshot, actor)
        SELECT id, 'triage_reviewed', 'approved', 'Historical decision', recommendation_id,
               submitted_recommendation, 'local-approver' FROM incidents WHERE title <> 'pending';
        INSERT INTO lifecycle_events (incident_id, from_status, to_status, assigned_team, actor)
        SELECT id, 'INVESTIGATING', 'AWAITING_APPROVAL', assigned_team, 'local-analyst' FROM incidents;
        INSERT INTO recovery_evidence (incident_id, recommendation_id, report_id, kind, result, details, actor)
        SELECT id, recommendation_id, gen_random_uuid(), 'remediation_outcome', 'succeeded',
               '{"note":"Synthetic"}', 'local-approver' FROM incidents WHERE title = 'closed';
        INSERT INTO recovery_evidence (incident_id, recommendation_id, report_id, kind, result, details, actor)
        SELECT id, recommendation_id, gen_random_uuid(), 'recovery_verification', 'passed',
               '{"endpoint":"/checkout","status_codes":[200,200,200]}', 'local-analyst'
        FROM incidents WHERE title = 'closed';
        INSERT INTO postmortems (incident_id, verification_report_id, impact, root_cause, resolution, actor)
        SELECT incident_id, report_id, 'Historical impact', 'Fixture', 'Restored', actor
        FROM recovery_evidence WHERE kind = 'recovery_verification';
        INSERT INTO incident_routing (incident_id, classification, policy_version, priority, team,
                                      reason, actor, created_at, response_due_at, resolution_due_at)
        SELECT id, '{}', '1.0', 'P1', assigned_team, 'Fixture', 'local-analyst', now(),
               now() + interval '15 minutes', now() + interval '4 hours' FROM incidents;
        INSERT INTO sla_escalations (incident_id, target, recipient, actor, created_at)
        SELECT id, 'response', 'Incident Commander', 'local-analyst', now() FROM incidents;
    """)
    before = snapshot(db)
    routing = db.exec_driver_sql("SELECT * FROM incident_routing ORDER BY incident_id").all()
    escalations = db.exec_driver_sql("SELECT * FROM sla_escalations ORDER BY incident_id").all()
    command.upgrade(config, "0011")
    assert snapshot_without_author(db) == before
    assert db.exec_driver_sql("SELECT * FROM incident_routing ORDER BY incident_id").all() == routing
    assert db.exec_driver_sql("SELECT * FROM sla_escalations ORDER BY incident_id").all() == escalations
    command.downgrade(config, "0010")
    assert snapshot(db) == before
    command.upgrade(config, "0011")

    for table, constraint in (
        ("incidents", "ck_incident_recommendation_author"),
        ("audit_events", "ck_audit_event_recommendation_author"),
    ):
        for assignments in (
            "recommendation_author = ''",
            "recommendation_author = chr(9) || '  '",
            "recommendation_author = 'analyst-2', recommendation_id = NULL",
        ):
            with pytest.raises(IntegrityError) as failure, db.begin_nested():
                db.exec_driver_sql(f"UPDATE {table} SET {assignments}")
            assert failure.value.orig.diag.constraint_name == constraint
        with db.begin_nested() as savepoint:
            db.exec_driver_sql(f"UPDATE {table} SET recommendation_author = 'analyst-2'")
            with pytest.raises(RuntimeError, match="discard recommendation author history"), db.begin_nested():
                command.downgrade(config, "0010")
            assert db.scalar(text("SELECT version_num FROM alembic_version")) == "0011"
            assert db.scalar(text(f"SELECT count(*) FROM {table} WHERE recommendation_author = 'analyst-2'")) > 0
            savepoint.rollback()
    assert snapshot_without_author(db) == before



def test_legacy_rejection_cannot_clear_id_without_author(migration):
    config, db = migration
    command.upgrade(config, "0011")
    db.exec_driver_sql("""
        INSERT INTO incidents (id, title, status, created_at, assigned_team, recommendation_id,
                               submitted_recommendation, recommendation_author, version)
        VALUES (gen_random_uuid(), 'Known author', 'AWAITING_APPROVAL', now(), 'Checkout',
                gen_random_uuid(), '{"summary":"Fixture","runbook_excerpt":"Inspect"}', 'analyst-2', 4)
    """)
    before = snapshot(db)
    # Simulate the writes of the 0010-compatible rejection route, including
    # its missing author assignment. All must roll back on the 0011 check.
    with pytest.raises(IntegrityError) as failure, db.begin_nested():
        db.exec_driver_sql("""
            INSERT INTO audit_events (incident_id, event_type, decision, note, recommendation_id,
                                      recommendation_snapshot, actor)
            SELECT id, 'triage_reviewed', 'rejected', 'Legacy rejection', recommendation_id,
                   submitted_recommendation, 'local-approver' FROM incidents;
            INSERT INTO lifecycle_events (incident_id, from_status, to_status, assigned_team, actor)
            SELECT id, 'AWAITING_APPROVAL', 'INVESTIGATING', assigned_team, 'local-approver' FROM incidents;
            UPDATE incidents SET status = 'INVESTIGATING', version = version + 1,
                                 recommendation_id = NULL, submitted_recommendation = NULL
        """)
    assert failure.value.orig.diag.constraint_name == "ck_incident_recommendation_author"
    assert snapshot(db) == before


@pytest.mark.parametrize("table", ["incidents", "audit_events"])
def test_downgrade_waits_for_concurrent_author_write(table):
    # Commit a private schema so both connections see the same migrated tables.
    # Never run a downgrade or write these fixtures in the API schema.
    schema = f"migration_race_{uuid4().hex}"
    config_path = str(Path(__file__).resolve().parents[1] / "alembic.ini")
    try:
        with engine.begin() as db:
            db.exec_driver_sql(f"CREATE SCHEMA {schema}")
            db.exec_driver_sql(f"SET LOCAL search_path TO {schema}")
            assert db.scalar(text("SELECT current_schema()")) == schema
            config = Config(config_path)
            config.attributes["connection"] = db
            command.upgrade(config, "0011")
            db.exec_driver_sql("""
                INSERT INTO incidents (id, title, status, created_at, assigned_team, recommendation_id,
                                       submitted_recommendation, version)
                VALUES (gen_random_uuid(), 'Downgrade race', 'AWAITING_APPROVAL', now(), 'Checkout',
                        gen_random_uuid(), '{"summary":"Fixture","runbook_excerpt":"Inspect"}', 4);
                INSERT INTO audit_events (incident_id, event_type, decision, note, recommendation_id,
                                          recommendation_snapshot, actor)
                SELECT id, 'triage_reviewed', 'approved', 'Fixture decision', recommendation_id,
                       submitted_recommendation, 'local-approver' FROM incidents
            """)

        downgrade_pid = Queue(maxsize=1)

        def downgrade():
            with engine.begin() as db:
                db.exec_driver_sql(f"SET LOCAL search_path TO {schema}")
                assert db.scalar(text("SELECT current_schema()")) == schema
                db.exec_driver_sql("SET LOCAL lock_timeout = '15s'")
                downgrade_pid.put(db.scalar(text("SELECT pg_backend_pid()")))
                config = Config(config_path)
                config.attributes["connection"] = db
                command.downgrade(config, "0010")

        with ThreadPoolExecutor(max_workers=1) as worker:
            with engine.begin() as writer:
                writer.exec_driver_sql(f"SET LOCAL search_path TO {schema}")
                assert writer.scalar(text("SELECT current_schema()")) == schema
                writer_pid = writer.scalar(text("SELECT pg_backend_pid()"))
                assert writer.exec_driver_sql(
                    f"UPDATE {table} SET recommendation_author = 'analyst-2'"
                ).rowcount == 1
                future = worker.submit(downgrade)
                pid = downgrade_pid.get(timeout=10)
                # Keep the author uncommitted until PostgreSQL confirms the
                # downgrade is waiting on this writer. A missing preflight
                # table lock would wait only at DROP, after the author checks.
                deadline = monotonic() + 10
                while not writer.scalar(
                    text("SELECT :writer = ANY(pg_blocking_pids(:downgrader))"),
                    {"writer": writer_pid, "downgrader": pid},
                ):
                    assert not future.done(), "Downgrade completed before the author write committed"
                    assert monotonic() < deadline, "Downgrade did not wait for the concurrent writer"
                    sleep(0.01)
            # Commit the author before allowing the worker to complete. The
            # guard must re-read it under the table lock and refuse downgrade.
            with pytest.raises(RuntimeError, match="discard recommendation author history"):
                future.result(timeout=20)

        with engine.begin() as db:
            db.exec_driver_sql(f"SET LOCAL search_path TO {schema}")
            assert db.scalar(text("SELECT version_num FROM alembic_version")) == "0011"
            assert db.scalar(text(f"SELECT recommendation_author FROM {table}")) == "analyst-2"
    finally:
        with engine.begin() as db:
            db.exec_driver_sql(f"DROP SCHEMA IF EXISTS {schema} CASCADE")


def test_resume_migration_preserves_history_and_blocks_loss(migration):
    config, db = migration
    command.upgrade(config, "0011")
    db.exec_driver_sql("""
        INSERT INTO incidents (id, title, status, created_at, assigned_team, recommendation_id,
                               submitted_recommendation, recommendation_author, version)
        VALUES (gen_random_uuid(), 'Failed checkout', 'ESCALATED', now(), 'Checkout',
                gen_random_uuid(), '{"summary":"Fixture","runbook_excerpt":"Inspect"}', 'analyst', 7);
        INSERT INTO audit_events (incident_id, event_type, decision, note, recommendation_id,
                                  recommendation_snapshot, recommendation_author, actor)
        SELECT id, 'triage_reviewed', 'approved', 'Fixture', recommendation_id,
               submitted_recommendation, recommendation_author, 'approver' FROM incidents;
        INSERT INTO recovery_evidence (incident_id, recommendation_id, report_id, kind, result, details, actor)
        SELECT id, recommendation_id, gen_random_uuid(), 'remediation_outcome', 'failed',
               '{"note":"Failed"}', 'approver' FROM incidents;
        INSERT INTO lifecycle_events (incident_id, from_status, to_status, assigned_team, actor)
        SELECT id, 'REMEDIATING', 'ESCALATED', assigned_team, 'approver' FROM incidents;
        SET CONSTRAINTS ALL IMMEDIATE
    """)
    before = snapshot(db)
    command.upgrade(config, "0012")
    assert snapshot(db) == {**before, "lifecycle_events": [(*row, None) for row in before["lifecycle_events"]]}
    command.downgrade(config, "0011")
    assert snapshot(db) == before
    command.upgrade(config, "0012")
    insert = text("""
        INSERT INTO lifecycle_events (incident_id, from_status, to_status, assigned_team, actor, resume_reason)
        SELECT id, 'ESCALATED', 'INVESTIGATING', assigned_team, 'commander', :reason FROM incidents
    """)
    for reason in (None, "", "  \t"):
        with pytest.raises(IntegrityError, match="ck_lifecycle_resume_reason"), db.begin_nested():
            db.execute(insert, {"reason": reason})
    with pytest.raises(IntegrityError, match="ck_lifecycle_resume_reason"), db.begin_nested():
        db.exec_driver_sql("UPDATE lifecycle_events SET resume_reason = 'Unrelated'")
    db.execute(insert, {"reason": "Reassess"})
    saved = snapshot(db)
    with pytest.raises(RuntimeError, match="discard resume history"), db.begin_nested():
        command.downgrade(config, "0011")
    assert db.scalar(text("SELECT version_num FROM alembic_version")) == "0012"
    assert snapshot(db) == saved
