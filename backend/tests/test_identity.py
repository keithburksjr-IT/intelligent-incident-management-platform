"""Identity and recommendation authorship across multiple synthetic principals."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi import HTTPException, Request
from fastapi.testclient import TestClient

from app.auth import Principal, principal
from app.database import SessionLocal, settings
from app.main import app
from app.models import Incident

BASE = "/api/v1/incidents"
ENDPOINT = "/checkout"
RECOMMENDATION = {"summary": "Inspect synthetic logs", "runbook_excerpt": "Reproduce safely"}
CLASSIFICATION = {
    "service": "Checkout", "category": "Application", "subcategory": "HTTP 5xx",
    "impact": "low", "urgency": "low",
}
USERS = {
    "local-analyst": Principal("local-analyst", frozenset({"analyst"})),
    "analyst-2": Principal("analyst-2", frozenset({"analyst"})),
    "local-approver": Principal("local-approver", frozenset({"approver"})),
    "approver-2": Principal("approver-2", frozenset({"approver"})),
    "dual": Principal("dual", frozenset({"analyst", "approver"})),
    "commander": Principal("commander", frozenset({"incident_commander", "viewer"})),
    "local-coordinator": Principal("local-coordinator", frozenset({"problem_coordinator", "viewer"})),
    "local-coordinator-2": Principal("local-coordinator-2", frozenset({"problem_coordinator"})),
}


def headers(actor):
    return {"Authorization": f"Bearer {actor}"}


@pytest.fixture
def workflow():
    # Test-only principals. Production still parses exactly the existing local accounts.
    def authenticate(request: Request):
        user = USERS.get(request.headers.get("authorization", "").removeprefix("Bearer "))
        if user is None:
            raise HTTPException(401, "Unknown test principal")
        return user

    ids = []
    app.dependency_overrides[principal] = authenticate
    with TestClient(app) as client:
        def create(actor="local-analyst", **extra):
            response = client.post(BASE, headers=headers(actor), json={
                "title": "Synthetic checkout failure", "request_id": str(uuid4()),
                "endpoint": ENDPOINT, "status_code": 500, "observed_at": "2026-12-14T12:00:00Z",
                **extra,
            })
            assert response.status_code == 201, response.text
            data = response.json()
            ids.append(data["id"])
            return data
        try:
            yield client, create
        finally:
            app.dependency_overrides.pop(principal)
            with SessionLocal() as db:
                for incident_id in ids:
                    db.delete(db.get(Incident, incident_id))
                db.commit()


def detail(data):
    return f"{BASE}/{data['id']}"


def post(client, data, operation, actor, **fields):
    response = client.post(f"{detail(data)}/{operation}", headers=headers(actor),
                           json={"expected_version": data["version"], **fields})
    assert response.status_code == 200, response.text
    return response.json()


def review(client, data, actor, decision="approved", **overrides):
    return client.post(f"/api/incidents/{data['id']}/reviews", headers=headers(actor), json={
        "expected_version": data["version"], "recommendation_id": data["recommendation_id"],
        "decision": decision, **overrides,
    })


def read(client, data):
    response = client.get(detail(data), headers=headers("commander"))
    assert response.status_code == 200
    return response.json()


def investigating(client, data, actor):
    assigned = post(client, data, "assign", actor, team="Checkout")
    assert assigned["lifecycle_events"][-1]["actor"] == actor
    return post(client, assigned, "investigate", actor)


def submit(client, data, actor, recommendation=RECOMMENDATION):
    return post(client, data, "submit-for-approval", actor, recommendation=recommendation)


@pytest.mark.parametrize("analyst,approver", [("local-analyst", "local-approver"), ("analyst-2", "approver-2")])
def test_actor_attribution_through_closure(workflow, analyst, approver):
    client, create = workflow
    # Both create-with-classification and explicit routing must use the actor.
    for classified in (True, False):
        data = create(analyst, **({"classification": CLASSIFICATION} if classified else {}))
        if not classified:
            data = post(client, data, "route", analyst, classification=CLASSIFICATION)
        assert data["routing"]["actor"] == analyst
        assert data["lifecycle_events"][-1]["actor"] == analyst
        with SessionLocal() as db:
            route = db.get(Incident, data["id"]).routing
            route.response_due_at = datetime.now(timezone.utc) - timedelta(days=2)
            route.resolution_due_at = datetime.now(timezone.utc) - timedelta(days=1)
            db.commit()
        result = client.post("/api/v1/sla/check", headers=headers(analyst), params={"incident_id": data["id"]})
        assert result.status_code == 200, result.text
        assert {event["target"] for event in result.json()} == {"response", "resolution"}
        assert all(event["actor"] == analyst for event in result.json())
        assert all(event["actor"] == analyst for event in read(client, data)["routing"]["escalations"])

    active = investigating(client, create(analyst), analyst)
    pending = submit(client, active, analyst)
    assert pending["recommendation_author"] == analyst
    assert all(event["actor"] == analyst for event in pending["lifecycle_events"])
    rejected = review(client, pending, approver, "rejected")
    assert rejected.status_code == 201, rejected.text
    assert rejected.json()["actor"] == approver
    assert rejected.json()["recommendation_author"] == analyst
    active = read(client, pending)
    assert active["recommendation_author"] is None
    assert active["lifecycle_events"][-1]["actor"] == approver
    pending = submit(client, active, analyst)
    approved = review(client, pending, approver)
    assert approved.status_code == 201, approved.text
    assert approved.json()["actor"] == approver
    assert approved.json()["recommendation_author"] == analyst
    finish_workflow(client, read(client, pending), analyst, approver)


def finish_workflow(client, approved, analyst, approver):
    binding = {"recommendation_id": approved["recommendation_id"]}
    started = post(client, approved, "start-remediation", approver, **binding)
    assert started["lifecycle_events"][-1]["actor"] == approver
    verifying = post(client, started, "remediation-outcome", approver, **binding,
                     report_id=str(uuid4()), outcome="succeeded", note="Synthetic restoration")
    assert verifying["recovery_evidence"][-1]["actor"] == approver
    assert verifying["lifecycle_events"][-1]["actor"] == approver
    resolved = post(client, verifying, "verify-recovery", analyst, **binding,
                    report_id=str(uuid4()), endpoint=ENDPOINT, status_codes=[200, 201, 204])
    assert resolved["recovery_evidence"][-1]["actor"] == analyst
    assert resolved["lifecycle_events"][-1]["actor"] == analyst
    saved = post(client, resolved, "postmortem", analyst, postmortem={
        "verification_report_id": resolved["recovery_evidence"][-1]["report_id"],
        "impact": "Synthetic failure", "root_cause": "Fixture", "resolution": "Restored",
        "actions": [{"action": "Check fixture", "owner": "local-coordinator", "due_date": "2030-01-01"}],
    })
    assert saved["postmortem"]["actor"] == analyst
    action_id = saved["postmortem"]["actions"][0]["id"]
    action_path = f"/api/v1/corrective-actions/{action_id}"
    action = client.get(action_path, headers=headers("commander")).json()
    assert action["events"][0]["actor"] == analyst
    closed = post(client, saved, "close", "commander")
    assert closed["status"] == "CLOSED"
    assert closed["lifecycle_events"][-1]["actor"] == "commander"
    assert read(client, saved)["audit_events"] == approved["audit_events"]

    def advance(operation, actor, **fields):
        response = client.post(f"{action_path}/{operation}", headers=headers(actor),
                               json={"expected_version": action["version"], **fields})
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["events"][-1]["actor"] == actor
        return result

    action = advance("assign", "local-coordinator", owner="local-coordinator", due_date="2030-02-01")
    action = advance("start", "local-coordinator")
    action = advance("submit", "local-coordinator", evidence="Synthetic checks passed")
    action = advance("verify", "local-coordinator-2", decision="accepted", note="Independent verification")
    assert action["status"] == "CLOSED"


@pytest.mark.parametrize("setting,actor,role", [
    ("local_viewer_token", "local-viewer", "viewer"),
    ("local_analyst_token", "local-analyst", "analyst"),
    ("local_approver_token", "local-approver", "approver"),
    ("local_incident_commander_token", "local-incident-commander", "incident_commander"),
    ("local_problem_coordinator_token", "local-coordinator", "problem_coordinator"),
    ("local_second_coordinator_token", "local-coordinator-2", "problem_coordinator"),
])
def test_local_account_contract(monkeypatch, setting, actor, role):
    token = str(uuid4())
    monkeypatch.setattr(settings, setting, token)
    with TestClient(app) as client:
        response = client.get("/api/local/me", headers=headers(token))
        assert response.status_code == 200
        assert response.json() == {"actor": actor, "roles": [role]}


def test_dual_role_review_conflicts_and_resubmission(workflow):
    client, create = workflow
    assert client.get("/api/local/me", headers=headers("dual")).json() == {
        "actor": "dual", "roles": ["analyst", "approver"],
    }
    active = investigating(client, create("dual"), "dual")
    forged = client.post(f"{detail(active)}/submit-for-approval", headers=headers("dual"), json={
        "expected_version": active["version"], "recommendation": RECOMMENDATION,
        "recommendation_author": "someone-else",
    })
    assert forged.status_code == 422 and read(client, active) == active
    pending = submit(client, active, "dual")
    assert review(client, pending, "dual", recommendation_author="someone-else").status_code == 422
    for decision in ("approved", "rejected"):
        for fields, expected in (
            ({"expected_version": active["version"]}, 409),
            ({"recommendation_id": str(uuid4())}, 409),
            ({}, 403),
        ):
            assert review(client, pending, "dual", decision, **fields).status_code == expected
            assert read(client, pending) == pending
    with SessionLocal() as db:
        actual = db.get(Incident, pending["id"])
        assert actual.version == pending["version"]
        assert actual.recommendation_author == "dual"
        assert actual.audit_events == []
        assert len(actual.lifecycle_events) == len(pending["lifecycle_events"])
    decision = review(client, pending, "approver-2", "rejected")
    assert decision.status_code == 201, decision.text
    event = decision.json()
    assert event["actor"] == "approver-2" and event["recommendation_author"] == "dual"
    rejected = read(client, pending)
    assert rejected["recommendation_author"] is None and rejected["audit_events"] == [event]
    assert review(client, rejected, "dual").status_code == 422  # No active ID.
    assert review(client, rejected, "dual", recommendation_id=pending["recommendation_id"]).status_code == 409
    revised = submit(client, rejected, "analyst-2")
    assert review(client, revised, "dual").status_code == 201
    assert read(client, revised)["audit_events"][-1] == event
    another = submit(client, investigating(client, create("dual"), "dual"), "dual")
    assert review(client, another, "approver-2").status_code == 201
    decided = read(client, another)
    assert review(client, decided, "dual").status_code == 409
    assert read(client, decided) == decided


def test_concurrent_submissions_preserve_winning_author(workflow):
    client, create = workflow
    active = investigating(client, create(), "local-analyst")
    def send(actor):
        response = client.post(f"{detail(active)}/submit-for-approval", headers=headers(actor), json={
            "expected_version": active["version"],
            "recommendation": {**RECOMMENDATION, "summary": f"Submission from {actor}"},
        })
        return actor, response
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(send, ("local-analyst", "analyst-2")))
    assert sorted(response.status_code for _, response in outcomes) == [200, 409]
    actor, winner = next((actor, response.json()) for actor, response in outcomes if response.status_code == 200)
    current = read(client, active)
    assert current == winner
    assert current["recommendation_author"] == actor
    assert current["recommendation"]["summary"] == f"Submission from {actor}"
    assert current["lifecycle_events"][-1]["actor"] == actor
    assert len(current["lifecycle_events"]) == len(active["lifecycle_events"]) + 1


@pytest.mark.parametrize("invalid_actor,incident_author,audit_author", [
    (None, "local-analyst", "local-analyst"),
    ("", "local-analyst", "local-analyst"),
    (" \t", "local-analyst", "local-analyst"),
    ("local-analyst", "local-analyst", "local-analyst"),
    ("local-analyst", "local-analyst", "analyst-2"),
    ("local-analyst", "analyst-2", "local-analyst"),
], ids=["missing-actor", "empty-actor", "blank-actor", "both-authors", "incident-author", "audit-author"])
def test_stored_invalid_approval_refused(workflow, invalid_actor, incident_author, audit_author):
    client, create = workflow
    pending = submit(client, investigating(client, create(), "local-analyst"), "local-analyst")
    assert review(client, pending, "approver-2").status_code == 201
    with SessionLocal() as db:
        incident = db.get(Incident, pending["id"])
        # Deliberately corrupt the stored decision. Check each known-author
        # field independently, even when the other contains a different actor.
        incident.recommendation_author = incident_author
        incident.audit_events[0].recommendation_author = audit_author
        incident.audit_events[0].actor = invalid_actor
        db.commit()
    approved = read(client, pending)
    response = client.post(f"{detail(approved)}/start-remediation", headers=headers("approver-2"), json={
        "expected_version": approved["version"], "recommendation_id": approved["recommendation_id"],
    })
    assert response.status_code == 409
    assert read(client, approved) == approved


def test_unknown_historical_author_policy(workflow):
    client, create = workflow
    pending = submit(client, investigating(client, create(), "local-analyst"), "local-analyst")
    with SessionLocal() as db:
        db.get(Incident, pending["id"]).recommendation_author = None
        db.commit()
    historical = read(client, pending)
    assert review(client, historical, "approver-2").status_code == 409
    assert read(client, historical) == historical
    event = review(client, historical, "approver-2", "rejected")
    assert event.status_code == 201 and event.json()["recommendation_author"] is None
    revised = submit(client, read(client, historical), "analyst-2")
    assert review(client, revised, "approver-2").status_code == 201

    pending = submit(client, investigating(client, create(), "local-analyst"), "local-analyst")
    assert review(client, pending, "local-approver").status_code == 201
    # Represent a bound decision saved before the 0011 migration.
    with SessionLocal() as db:
        incident = db.get(Incident, pending["id"])
        incident.recommendation_author = None
        incident.audit_events[0].recommendation_author = None
        db.commit()
    approved = read(client, pending)
    finish_workflow(client, approved, "analyst-2", "approver-2")


def test_transition_routes_commit_once_and_persist(workflow, monkeypatch):
    client, create = workflow
    original_post = client.post
    original_commit = SessionLocal.class_.commit
    commits = []

    def counted_commit(session):
        original_commit(session)
        commits.append(session)

    def checked_post(url, **kwargs):
        commits.clear()
        response = original_post(url, **kwargs)
        assert response.is_success, response.text
        assert len(commits) == 1, url
        data = response.json()
        if "lifecycle_events" in data:
            # GET opens a different session after the write dependency closes.
            saved = read(client, data)
            for key in ("version", "status", "assigned_team", "lifecycle_events", "recommendation_id"):
                assert saved[key] == data[key], (url, key)
        return response

    with monkeypatch.context() as patch:
        patch.setattr(SessionLocal.class_, "commit", counted_commit)
        patch.setattr(client, "post", checked_post)
        analyst, approver = "local-analyst", "local-approver"
        create(classification=CLASSIFICATION)
        post(client, create(), "route", analyst, classification=CLASSIFICATION)
        pending = submit(client, investigating(client, create(), analyst), analyst)
        review(client, pending, approver)
        finish_workflow(client, read(client, pending), analyst, approver)


def test_caller_can_roll_back_transition(workflow):
    from app.incident_store import transition_incident

    client, create = workflow
    before = create()
    with SessionLocal() as db:
        changed = transition_incident(
            db, before["id"], before["version"], from_status="NEW", to_status="ASSIGNED",
            actor="local-analyst", team="Checkout", invalid_state_detail="Expected NEW",
        )
        assert changed.lifecycle_events[-1].to_status == "ASSIGNED"
        db.rollback()
    assert read(client, before) == before
