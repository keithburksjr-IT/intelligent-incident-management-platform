"""Issue #15: rejection is an API boundary, not a database write."""
import json
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select

from app.database import SessionLocal, settings
from app.main import app
from app.models import ActionEvent, CorrectiveAction, Evidence, Incident
from test_recovery import (
    ANALYST, APPROVER, COORD, VIEWER, postmortem_body, remediating_incident,
    resolved_incident,
)

INCIDENTS = "/api/v1/incidents"
ACTIONS = "/api/v1/corrective-actions"
LATEST = "/api/incidents/latest"
MAX_INT = 2_147_483_647
BODY_LIMIT = 1_048_576
CLASSIFICATION = {
    "service": "Checkout", "category": "Application", "subcategory": "HTTP 5xx",
    "impact": "high", "urgency": "medium", "security_indicator": "Data exposure",
}


def payload():
    return {
        "title": "Synthetic input validation", "description": "Test fixture",
        "request_id": f"input-{uuid4()}", "endpoint": "GET /test",
        "status_code": 500, "observed_at": datetime.now(timezone.utc).isoformat(),
    }


def count(model):
    with SessionLocal() as db:
        return db.scalar(select(func.count()).select_from(model))


def remove_request(request_id):
    # Use IDs rather than loading evidence: an unreadable timestamp must not
    # prevent cleanup of a synthetic regression case on a disposable database.
    with SessionLocal() as db:
        db.execute(delete(Incident).where(
            Incident.id.in_(select(Evidence.incident_id).where(Evidence.request_id == request_id))
        ))
        db.commit()


@pytest.fixture
def validation_client(monkeypatch):
    for role in ("viewer", "analyst", "approver", "problem_coordinator"):
        monkeypatch.setattr(settings, f"local_{role}_token", f"test-{role}")
    with TestClient(app, raise_server_exceptions=False) as client:
        body = payload()
        created = client.post(INCIDENTS, json=body, headers=ANALYST)
        try:
            assert created.status_code == 201, created.text
            yield client, created.json()
        finally:
            remove_request(body["request_id"])


def assert_reads(client, original):
    assert client.get(f"{INCIDENTS}/{original['id']}", headers=VIEWER).json() == original
    assert client.get(LATEST, headers=VIEWER).json() == original
    assert client.get(INCIDENTS, headers=VIEWER).json()[0] == original


@pytest.mark.parametrize("observed_at", [
    "9999-12-31T23:59:59-12:00",
    "0001-01-01T00:00:00+12:00",
    "1969-12-31T23:59:59.999999Z",
    "2999-01-01T00:00:00Z",
    "2026-01-01T00:00:00",
])
def test_invalid_observed_at(validation_client, observed_at):
    client, original = validation_client
    body = {**payload(), "observed_at": observed_at}
    before = count(Incident), count(Evidence)
    try:
        response = client.post(INCIDENTS, json=body, headers=ANALYST)
        assert response.status_code == 422, response.text
        assert (count(Incident), count(Evidence)) == before
        assert_reads(client, original)
    finally:
        remove_request(body["request_id"])


# Every free-text body field, including input-only fields in nested objects.
# Deliberately send ASCII JSON escapes so even lone surrogates reach the server.
@pytest.mark.parametrize("bad", ["\x00", "\ud800", "\udfff"])
@pytest.mark.parametrize("field", [
    "title", "description", "request_id", "endpoint",
    "classification.service", "classification.category", "classification.subcategory",
    "classification.impact", "classification.urgency", "classification.security_indicator",
])
def test_invalid_create_text(validation_client, field, bad):
    client, original = validation_client
    body = payload()
    body["classification"] = deepcopy(CLASSIFICATION)
    target = body
    keys = field.split(".")
    for key in keys[:-1]:
        target = target[key]
    target[keys[-1]] = bad
    before = count(Incident), count(Evidence)
    try:
        response = client.post(
            INCIDENTS, content=json.dumps(body),
            headers={**ANALYST, "Content-Type": "application/json"},
        )
        assert response.status_code == 422, response.text
        assert (count(Incident), count(Evidence)) == before
        assert_reads(client, original)
    finally:
        if field != "request_id":
            remove_request(body["request_id"])


@pytest.mark.parametrize("path", [INCIDENTS, ACTIONS, "/api/v1/sla/escalations"])
@pytest.mark.parametrize("offset,status", [(-1, 422), (0, 200), (MAX_INT, 200), (MAX_INT + 1, 422), (10**40, 422)])
def test_offset_bounds(validation_client, path, offset, status):
    client, original = validation_client
    assert client.get(path, params={"offset": offset}, headers=VIEWER).status_code == status
    assert_reads(client, original)


@pytest.mark.parametrize("suffix,method,headers,body", [
    ("", "GET", VIEWER, None),
    ("/assign", "POST", COORD, {"owner": "local-analyst", "due_date": "2030-01-01", "expected_version": 1}),
    ("/start", "POST", ANALYST, {"expected_version": 1}),
    ("/submit", "POST", ANALYST, {"evidence": "Synthetic evidence", "expected_version": 1}),
    ("/verify", "POST", COORD, {"decision": "accepted", "note": "Verified", "expected_version": 1}),
])
@pytest.mark.parametrize("action_id,status", [(0, 422), (-1, 422), (MAX_INT, 404), (MAX_INT + 1, 422), (10**40, 422)])
def test_action_id_bounds(validation_client, suffix, method, headers, body, action_id, status):
    client, original = validation_client
    assert client.request(method, f"{ACTIONS}/{action_id}{suffix}", headers=headers, json=body).status_code == status
    assert_reads(client, original)


def test_due_dates_validate_only_new_writes(resolved_incident):
    client, path, resolved = resolved_incident
    yesterday = (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
    today = datetime.now(timezone.utc).date().isoformat()
    tomorrow = (datetime.now(timezone.utc).date() + timedelta(days=1)).isoformat()
    body = postmortem_body(resolved)
    body["postmortem"]["actions"][0]["due_date"] = yesterday
    before = count(CorrectiveAction), count(ActionEvent)
    assert client.post(f"{path}/postmortem", json=body, headers=ANALYST).status_code == 422
    assert (count(CorrectiveAction), count(ActionEvent)) == before
    assert_reads(client, resolved)

    body["postmortem"]["actions"][0]["due_date"] = today
    body["postmortem"]["actions"][1]["due_date"] = tomorrow
    created = client.post(f"{path}/postmortem", json=body, headers=ANALYST)
    assert created.status_code == 200, created.text
    current = created.json()
    action_id = current["postmortem"]["actions"][0]["id"]
    action_path = f"{ACTIONS}/{action_id}"
    action = client.get(action_path, headers=VIEWER).json()
    assignment = {"expected_version": action["version"], "owner": "local-analyst", "due_date": yesterday}
    assert client.post(f"{action_path}/assign", json=assignment, headers=COORD).status_code == 422
    assert client.get(action_path, headers=VIEWER).json() == action
    assert_reads(client, current)
    assignment["due_date"] = tomorrow
    response = client.post(f"{action_path}/assign", json=assignment, headers=COORD)
    assert response.status_code == 200, response.text

    # Simulate a formerly valid due date that has since passed. Reads and
    # non-assignment lifecycle changes must still work.
    with SessionLocal() as db:
        item = db.get(CorrectiveAction, action_id)
        item.due_date = datetime.fromisoformat(yesterday).date()
        item.events[-1].due_date = item.due_date
        db.commit()
    overdue = client.get(action_path, headers=VIEWER).json()
    assert overdue["due_date"] == yesterday
    assert overdue["events"][-1]["due_date"] == yesterday
    assert client.post(f"{action_path}/start", json={"expected_version": overdue["version"]}, headers=ANALYST).status_code == 200
    assert_reads(client, current)


def test_body_limit_and_untrusted_error_size(validation_client):
    client, original = validation_client
    body = payload()
    encoded = json.dumps(body).encode()
    before = count(Incident), count(Evidence)
    headers = {**ANALYST, "Content-Type": "application/json"}
    try:
        response = client.post(INCIDENTS, content=encoded + b" " * (BODY_LIMIT + 1 - len(encoded)), headers=headers)
        assert response.status_code == 413, response.text[:200]
        assert len(response.content) < 1024
        assert (count(Incident), count(Evidence)) == before
        assert_reads(client, original)
        bad = {**body, "title": "X" * 100_000}
        response = client.post(INCIDENTS, json=bad, headers=ANALYST)
        assert response.status_code == 422
        assert len(response.content) < 1024
        assert (count(Incident), count(Evidence)) == before
        assert_reads(client, original)
        response = client.post(INCIDENTS, content=encoded + b" " * (BODY_LIMIT - len(encoded)), headers=headers)
        assert response.status_code == 201, response.text[:200]
    finally:
        remove_request(body["request_id"])
