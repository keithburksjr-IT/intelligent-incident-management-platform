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
    assignment["due_date"] = today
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
        response = client.post(INCIDENTS, json={**body, "SECRET" * 10_000: "extra"}, headers=ANALYST)
        assert response.status_code == 422
        assert len(response.content) < 1024 and b"SECRET" not in response.content
        assert (count(Incident), count(Evidence)) == before
        assert_reads(client, original)
        response = client.post(INCIDENTS, content=encoded + b" " * (BODY_LIMIT - len(encoded)), headers=headers)
        assert response.status_code == 201, response.text[:200]
    finally:
        remove_request(body["request_id"])


@pytest.mark.parametrize("bad", ["a\x00b", "a\ud800b", "a\udfffb"])
@pytest.mark.parametrize("method,suffix,headers,field", [
    ("PUT", "", ANALYST, "title"),
    ("PUT", "", ANALYST, "description"),
    ("PATCH", "", ANALYST, "title"),
    ("PATCH", "", ANALYST, "description"),
    ("POST", "/assign", ANALYST, "team"),
    ("POST", "/route", ANALYST, "classification.service"),
    ("POST", "/route", ANALYST, "classification.category"),
    ("POST", "/route", ANALYST, "classification.subcategory"),
    ("POST", "/route", ANALYST, "classification.impact"),
    ("POST", "/route", ANALYST, "classification.urgency"),
    ("POST", "/route", ANALYST, "classification.security_indicator"),
    ("POST", "/submit-for-approval", ANALYST, "recommendation.summary"),
    ("POST", "/submit-for-approval", ANALYST, "recommendation.runbook_excerpt"),
    ("POST", "/reviews", APPROVER, "note"),
    ("POST", "/reviews", APPROVER, "decision"),
    ("POST", "/remediation-outcome", APPROVER, "note"),
    ("POST", "/remediation-outcome", APPROVER, "outcome"),
    ("POST", "/verify-recovery", ANALYST, "endpoint"),
    ("POST", "/postmortem", ANALYST, "postmortem.impact"),
    ("POST", "/postmortem", ANALYST, "postmortem.root_cause"),
    ("POST", "/postmortem", ANALYST, "postmortem.resolution"),
    ("POST", "/postmortem", ANALYST, "postmortem.actions.0.action"),
    ("POST", "/postmortem", ANALYST, "postmortem.actions.0.owner"),
    ("POST", "/action-assign", COORD, "owner"),
    ("POST", "/action-submit", ANALYST, "evidence"),
    ("POST", "/action-verify", COORD, "note"),
    ("POST", "/action-verify", COORD, "decision"),
])
def test_invalid_mutation_text(validation_client, method, suffix, headers, field, bad):
    client, original = validation_client
    base = {"expected_version": original["version"]}
    rec = {"recommendation_id": str(uuid4())}
    report = {**rec, "report_id": str(uuid4())}
    today = datetime.now(timezone.utc).date().isoformat()
    bodies = {
        "": {"title": "Valid", "description": "Valid"},
        "/assign": {"team": "Checkout"},
        "/route": {"classification": deepcopy(CLASSIFICATION)},
        "/submit-for-approval": {"recommendation": {"summary": "Valid", "runbook_excerpt": "Valid"}},
        "/reviews": {**rec, "decision": "approved", "note": "Valid"},
        "/remediation-outcome": {**report, "outcome": "succeeded", "note": "Valid"},
        "/verify-recovery": {**report, "endpoint": "GET /test", "status_codes": [200]},
        "/postmortem": {"postmortem": {
            "verification_report_id": str(uuid4()), "impact": "Valid", "root_cause": "Valid",
            "resolution": "Valid", "actions": [{"action": "Valid", "owner": "local-analyst", "due_date": today}],
        }},
        "/action-assign": {"owner": "local-analyst", "due_date": today},
        "/action-submit": {"evidence": "Valid"},
        "/action-verify": {"note": "Valid", "decision": "accepted"},
    }
    body = {**base, **bodies[suffix]}
    target = body
    keys = field.split(".")
    for key in keys[:-1]:
        target = target[int(key)] if isinstance(target, list) else target[key]
    target[keys[-1]] = bad
    path = f"{INCIDENTS}/{original['id']}{suffix}"
    if suffix == "/reviews":
        path = f"/api/incidents/{original['id']}/reviews"
    if suffix.startswith("/action-"):
        path = f"{ACTIONS}/1/{suffix.removeprefix('/action-')}"
    before = count(Incident), count(Evidence), count(CorrectiveAction), count(ActionEvent)
    response = client.request(
        method, path, content=json.dumps(body),
        headers={**headers, "Content-Type": "application/json"},
    )
    assert response.status_code == 422, response.text
    assert (count(Incident), count(Evidence), count(CorrectiveAction), count(ActionEvent)) == before
    assert_reads(client, original)


@pytest.mark.parametrize("content", [
    b'{', b'{"title":"\xff"}', b'{"title":"\\ud800"}', b'{"\\udfff":"text"}',
    b'{"title":"\\u0000"}', b'{"\\u0000":"text"}', b'[' * 2000 + b']' * 2000,
])
def test_malformed_json_has_bounded_response(validation_client, content):
    client, original = validation_client
    before = count(Incident), count(Evidence)
    response = client.post(INCIDENTS, content=content, headers={**ANALYST, "Content-Type": "application/json"})
    assert response.status_code == 422, response.text[:200]
    assert len(response.content) < 1024
    assert (count(Incident), count(Evidence)) == before
    assert_reads(client, original)


def test_valid_unicode_and_timestamp_lower_bound(validation_client):
    client, original = validation_client
    body = {**payload(), "observed_at": "1969-12-31T12:00:00-12:00", "title": "Café 東京 😀"}
    try:
        response = client.post(INCIDENTS, json=body, headers=ANALYST)
        assert response.status_code == 201, response.text
        assert response.json()["title"] == body["title"]
        assert response.json()["evidence"][0]["observed_at"] == "1970-01-01T00:00:00Z"
    finally:
        remove_request(body["request_id"])
    assert_reads(client, original)


def test_observed_at_future_boundary(validation_client, monkeypatch):
    from app import schemas

    client, original = validation_client
    now = datetime.now(timezone.utc)
    monkeypatch.setattr(schemas, "utc_now", lambda: now)
    maximum = now + timedelta(minutes=5)
    before = count(Incident), count(Evidence)
    invalid = {**payload(), "observed_at": (maximum + timedelta(microseconds=1)).isoformat()}
    assert client.post(INCIDENTS, json=invalid, headers=ANALYST).status_code == 422
    assert (count(Incident), count(Evidence)) == before
    assert_reads(client, original)
    valid = {**payload(), "observed_at": maximum.isoformat()}
    try:
        assert client.post(INCIDENTS, json=valid, headers=ANALYST).status_code == 201
    finally:
        remove_request(valid["request_id"])
    assert_reads(client, original)


def test_old_but_representable_evidence_is_readable(validation_client):
    from sqlalchemy import update

    client, original = validation_client
    historical = datetime(1960, 1, 1, tzinfo=timezone.utc)
    with SessionLocal() as db:
        db.execute(update(Evidence).where(Evidence.incident_id == original["id"]).values(observed_at=historical))
        db.commit()
    original["evidence"][0]["observed_at"] = "1960-01-01T00:00:00Z"
    assert_reads(client, original)


def test_oversized_body_preserves_cors_header():
    origin = "http://localhost:5173"
    with TestClient(app) as client:
        response = client.post(
            INCIDENTS,
            content=b"{}" + b" " * (BODY_LIMIT - 1),
            headers={"Origin": origin, "Content-Type": "application/json"},
        )
    assert response.status_code == 413
    assert response.headers.get("Access-Control-Allow-Origin") == origin


@pytest.mark.parametrize("extra,expected", [(0, 200), (1, 413)])
@pytest.mark.parametrize("headers", [[], [(b"content-length", b"1")]])
def test_streamed_body_limit(extra, expected, headers):
    import asyncio

    from starlette.responses import JSONResponse
    from app.request_validation import RequestBodyValidation

    sent = []
    downstream_calls = []
    messages = iter([
        {"type": "http.request", "body": b" " * (BODY_LIMIT - 2), "more_body": True},
        {"type": "http.request", "body": b"{}" + b" " * extra, "more_body": False},
    ])
    scope = {"type": "http", "method": "POST", "headers": headers}

    async def receive():
        return next(messages)

    async def send(message):
        sent.append(message)

    async def downstream(scope, receive, send):
        message = await receive()
        downstream_calls.append(message)
        await JSONResponse({"ok": True})(scope, receive, send)

    asyncio.run(RequestBodyValidation(downstream)(scope, receive, send))
    assert sent[0]["status"] == expected
    if expected == 200:
        assert len(downstream_calls) == 1
        assert len(downstream_calls[0]["body"]) == BODY_LIMIT
        assert not downstream_calls[0]["more_body"]
    else:
        assert not downstream_calls
        assert len(sent[-1]["body"]) < 1024


def test_historical_unrepresentable_evidence_diagnostic(validation_client):
    from sqlalchemy import text

    _, original = validation_client
    with SessionLocal() as db:
        db.execute(text("SET LOCAL TIME ZONE 'UTC'"))
        db.execute(text("""
            UPDATE evidence
            SET observed_at = TIMESTAMPTZ '9999-12-31T23:59:59-12:00'
            WHERE incident_id = :incident_id
        """), {"incident_id": original["id"]})
        diagnostic = text("""
            SELECT incident_id, id AS evidence_id, observed_at::text AS stored_observed_at
            FROM evidence
            WHERE observed_at < TIMESTAMPTZ '0001-01-01 00:00:00+00'
               OR observed_at > TIMESTAMPTZ '9999-12-31 23:59:59.999999+00'
            ORDER BY incident_id, id
        """)
        rows = db.execute(diagnostic).mappings().all()
        matched = next(row for row in rows if str(row["incident_id"]) == original["id"])
        assert matched["stored_observed_at"].startswith("10000-01-01")
        assert db.execute(diagnostic).mappings().all() == rows
        # Roll back the synthetic legacy corruption; the diagnostic is read-only.
        db.rollback()
