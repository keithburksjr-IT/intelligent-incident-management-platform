"""Exercise real revisions in a throwaway schema, never downgrade the API schema."""

from pathlib import Path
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
    command.upgrade(config, "head")
    assert snapshot(db) == before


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
