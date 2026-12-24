from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from app.database import SessionLocal, settings
from app.main import app
from app.models import Incident, LifecycleEvent
from app.policy import Classification, decide
from app.routing import target

BASE = "/api/v1/incidents"
CLASSIFICATION = {
    "service": "Checkout", "category": "Application", "subcategory": "HTTP 5xx",
    "impact": "low", "urgency": "low",
}


def token(role):
    return {"Authorization": f"Bearer test-{role}"}


ANALYST = token("analyst")
VIEWER = token("viewer")


@pytest.fixture
def client(monkeypatch):
    for role in ("analyst", "viewer", "approver", "incident_commander", "problem_coordinator"):
        monkeypatch.setattr(settings, f"local_{role}_token", f"test-{role}")
    with TestClient(app) as http:
        yield http


@pytest.fixture
def create(client):
    ids = []

    def new(**extra):
        response = client.post(BASE, headers=ANALYST, json={
            "title": "Synthetic incident", "request_id": str(uuid4()), "endpoint": "/checkout",
            "status_code": 500, "observed_at": "2026-01-01T00:00:00Z", **extra,
        })
        assert response.status_code == 201, response.text
        incident = response.json()
        ids.append(incident["id"])
        return incident

    yield new
    with SessionLocal() as db:
        for incident_id in ids:
            db.delete(db.get(Incident, incident_id))
        db.commit()


def test_policy_matrix_and_coverage(client):
    assert client.get("/api/v1/routing-policy").status_code == 401
    policy = client.get("/api/v1/routing-policy", headers=VIEWER).json()
    levels = ["high", "medium", "low"]
    for impact, row in zip(levels, ["123", "234", "344"]):
        for urgency, number in zip(levels, row):
            values = {**CLASSIFICATION, "impact": impact, "urgency": urgency}
            assert decide(Classification(**values))[1] == f"P{number}"
    assert policy["teams"] == {
        "Cybersecurity": "Cyber/SOC", "AI Security": "Cyber/SOC",
        "Application": "Application Support", "Database": "Database Operations",
        "Network": "Network Operations", "Infrastructure": "Infrastructure Operations",
        "Unclassified": "Service Desk",
    }
    for category, team in policy["teams"].items():
        for subcategory in policy["subcategories"][category]:
            values = {**CLASSIFICATION, "category": category, "subcategory": subcategory}
            assert decide(Classification(**values))[0] == team


@pytest.mark.parametrize("fields,team,priority,response,resolution", [
    ({}, "Application Support", "P4", 240, 4320),
    ({"category": "AI Security", "subcategory": "Suspected prompt injection", "impact": "high"},
     "Cyber/SOC", "P3", 60, 1440),
    ({"category": "Cybersecurity", "subcategory": "Data exposure"}, "Cyber/SOC", "P2", 30, 480),
    ({"security_indicator": "Unauthorized agent activity"}, "Cyber/SOC", "P2", 30, 480),
    ({"impact": "high", "urgency": "high", "security_indicator": "Unauthorized access"},
     "Cyber/SOC", "P1", 15, 240),
])
def test_classified_create(client, create, fields, team, priority, response, resolution):
    inputs = {**CLASSIFICATION, **fields}
    data = create(classification=inputs)
    assert (data["version"], data["status"], data["assigned_team"]) == (2, "ASSIGNED", team)
    assignment, = data["lifecycle_events"]
    assert assignment["from_status"] == "NEW" and assignment["assigned_team"] == team
    route = data["routing"]
    assert route["team"] == team and route["priority"] == priority
    assert route["policy_version"] == "1.0" and route["actor"] == "local-analyst"
    assert team in route["reason"] and priority in route["reason"]
    assert route["classification"] == {"security_indicator": None, **inputs}
    start = datetime.fromisoformat(data["created_at"])
    for name, minutes in (("response", response), ("resolution", resolution)):
        assert route[name]["status"] == "pending"
        assert datetime.fromisoformat(route[name]["due_at"]) == start + timedelta(minutes=minutes)
    path = f"{BASE}/{data['id']}"
    assert client.get(path, headers=VIEWER).json() == data
    assert client.post(f"{path}/assign", headers=ANALYST, json={
        "expected_version": 2, "team": "Override",
    }).status_code == 409
    assert client.get(path, headers=VIEWER).json() == data


def test_routing_denials_and_race(client, create):
    new = create()
    path = f"{BASE}/{new['id']}"
    url = path + "/route"
    body = {"expected_version": 1, "classification": CLASSIFICATION}
    assert client.post(url, json=body).status_code == 401
    for role in ("viewer", "approver", "incident_commander", "problem_coordinator"):
        assert client.post(url, headers=token(role), json=body).status_code == 403
        assert client.post("/api/v1/sla/check", headers=token(role)).status_code == 403
    for invalid in ({"priority": "P1"}, {"team": "Override"}, {"category": "AI Security"},
                    {"security_indicator": "unknown"}, {"impact": "urgent"}, {"service": " "}):
        payload = {**body, "classification": {**CLASSIFICATION, **invalid}}
        assert client.post(url, headers=ANALYST, json=payload).status_code == 422
    assert client.post(url, headers=ANALYST, json={**body, "expected_version": 2}).status_code == 409
    assert client.get(path, headers=VIEWER).json() == new

    def fail_assignment(mapper, connection, target):
        raise RuntimeError("Synthetic assignment failure")

    event.listen(LifecycleEvent, "before_insert", fail_assignment)
    try:
        with pytest.raises(RuntimeError, match="Synthetic assignment failure"):
            client.post(url, headers=ANALYST, json=body)
    finally:
        event.remove(LifecycleEvent, "before_insert", fail_assignment)
    assert client.get(path, headers=VIEWER).json() == new
    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(lambda data: client.post(url, headers=ANALYST, json=data), (body, body)))
    assert sorted(r.status_code for r in results) == [200, 409]
    saved = next(r.json() for r in results if r.status_code == 200)
    assert client.post(url, headers=ANALYST, json={**body, "expected_version": 2}).status_code == 409
    assert client.get(path, headers=VIEWER).json() == saved


def test_target_deadline_boundary():
    due = datetime.now(timezone.utc)
    later = due + timedelta(microseconds=1)
    assert target(due, None, due).status == "pending"
    assert target(due, due, later).status == "met"
    assert target(due, later, later).status == "breached"
    assert target(due, None, later).status == "breached"


def test_concurrent_sla_checks_preserve_history(client, create):
    new = create()
    with SessionLocal() as db:
        db.get(Incident, new["id"]).created_at -= timedelta(days=4)
        db.commit()
    path = f"{BASE}/{new['id']}"
    routed = client.post(path + "/route", headers=ANALYST, json={
        "expected_version": 1, "classification": CLASSIFICATION,
    }).json()
    check = f"/api/v1/sla/check?incident_id={new['id']}"
    assert routed["routing"]["escalations"] == []
    assert routed["routing"]["response"]["status"] == "breached"
    assert client.post(check, headers=VIEWER).status_code == 403
    assert client.get(path, headers=VIEWER).json() == routed
    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(lambda _: client.post(check, headers=ANALYST), range(2)))
    assert all(r.status_code == 200 for r in results)
    assert sorted(len(r.json()) for r in results) == [0, 2]
    assert client.post(check, headers=ANALYST).json() == []
    events = next(r.json() for r in results if r.json())
    assert {e["target"] for e in events} == {"response", "resolution"}
    assert all(e["recipient"] == "Incident Commander" for e in events)
    listed = client.get("/api/v1/sla/escalations", headers=token("incident_commander")).json()
    assert all(e in listed for e in events)
    routed["routing"]["escalations"] = events
    assert client.get(path, headers=VIEWER).json() == routed
    started = client.post(path + "/investigate", headers=ANALYST, json={"expected_version": 2}).json()
    assert started["routing"]["response"]["completed_at"]
    assert started["routing"]["response"]["status"] == "breached"


def test_security_route_requires_review_and_freezes_verified_sla(client, create):
    data = create(classification={
        **CLASSIFICATION, "category": "AI Security", "subcategory": "Unauthorized agent activity",
    })
    path = f"{BASE}/{data['id']}"
    check = f"/api/v1/sla/check?incident_id={data['id']}"
    approver = token("approver")

    def post(operation, version, headers=ANALYST, **fields):
        response = client.post(f"{path}/{operation}", headers=headers, json={
            "expected_version": version, **fields,
        })
        assert response.status_code == 200, response.text
        return response.json()

    investigating = post("investigate", 2)
    response = investigating["routing"]["response"]
    assert response["status"] == "met"
    assert response["completed_at"] == investigating["lifecycle_events"][-1]["created_at"]
    pending = post("submit-for-approval", 3, recommendation={
        "summary": "Review synthetic activity", "runbook_excerpt": "Confirm synthetic state",
    })
    binding = {"recommendation_id": pending["recommendation_id"]}
    assert client.post(path + "/start-remediation", headers=approver, json={
        "expected_version": 4, **binding,
    }).status_code == 409
    assert client.get(path, headers=VIEWER).json() == pending
    assert client.post(f"/api/incidents/{data['id']}/reviews", headers=approver, json={
        "expected_version": 4, **binding, "decision": "approved",
    }).status_code == 201
    post("start-remediation", 5, approver, **binding)
    post("remediation-outcome", 6, approver, **binding, report_id=str(uuid4()),
         outcome="succeeded", note="Synthetic outcome")
    resolved = post("verify-recovery", 7, **binding, report_id=str(uuid4()),
                    endpoint="/checkout", status_codes=[200, 201, 204])
    assert resolved["status"] == "RESOLVED"
    assert resolved["routing"]["response"] == response
    resolution = resolved["routing"]["resolution"]
    assert resolution["status"] == "met"
    assert resolution["completed_at"] == resolved["lifecycle_events"][-1]["created_at"]
    assert client.post(check, headers=ANALYST).json() == []
    assert client.get(path, headers=VIEWER).json() == resolved


def test_response_breach_only_and_late_acknowledgement(client, create):
    new = create()
    with SessionLocal() as db:
        db.get(Incident, new["id"]).created_at -= timedelta(minutes=20)
        db.commit()
    path = f"{BASE}/{new['id']}"
    routed = client.post(path + "/route", headers=ANALYST, json={
        "expected_version": 1, "classification": {**CLASSIFICATION, "impact": "high", "urgency": "high"},
    }).json()
    assert routed["routing"]["response"]["status"] == "breached"
    assert routed["routing"]["resolution"]["status"] == "pending"
    client.post(path + "/investigate", headers=ANALYST, json={"expected_version": 2}).raise_for_status()
    check = f"/api/v1/sla/check?incident_id={new['id']}"
    escalation, = client.post(check, headers=ANALYST).json()
    assert escalation["target"] == "response"
    assert client.post(check, headers=ANALYST).json() == []
