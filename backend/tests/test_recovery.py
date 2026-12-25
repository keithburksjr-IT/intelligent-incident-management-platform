from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from app.database import SessionLocal, settings
from app.main import app
from app.models import ActionEvent, Incident, LifecycleEvent

ANALYST = {"Authorization": "Bearer test-analyst"}
APPROVER = {"Authorization": "Bearer test-approver"}
VIEWER = {"Authorization": "Bearer test-viewer"}
COMMANDER = {"Authorization": "Bearer test-incident_commander"}
COORD = {"Authorization": "Bearer test-problem_coordinator"}
OTHER = {"Authorization": "Bearer test-second_coordinator"}
ENDPOINT = "POST /api/checkout"


@pytest.fixture
def remediating_incident(monkeypatch):
    for role in ("viewer", "analyst", "approver", "incident_commander", "problem_coordinator", "second_coordinator"):
        monkeypatch.setattr(settings, f"local_{role}_token", f"test-{role}")
    with TestClient(app) as client:
        created = client.post("/api/v1/incidents", headers=ANALYST, json={
            "title": "Synthetic checkout failure",
            "request_id": f"test-recovery-{uuid4()}",
            "endpoint": ENDPOINT,
            "status_code": 500,
            "observed_at": "2026-12-14T12:00:00Z",
        })
        assert created.status_code == 201
        incident_id = created.json()["id"]
        path = f"/api/v1/incidents/{incident_id}"
        try:
            assert client.post(f"{path}/assign", headers=ANALYST, json={
                "team": "Checkout", "expected_version": 1,
            }).status_code == 200
            assert client.post(f"{path}/investigate", headers=ANALYST, json={
                "expected_version": 2,
            }).status_code == 200
            awaiting = client.post(f"{path}/submit-for-approval", headers=ANALYST, json={
                "expected_version": 3,
                "recommendation": {"summary": "Inspect checkout", "runbook_excerpt": "Check synthetic responses"},
            })
            assert awaiting.status_code == 200
            recommendation_id = awaiting.json()["recommendation_id"]
            approval = client.post(f"/api/incidents/{incident_id}/reviews", headers=APPROVER, json={
                "decision": "approved", "expected_version": 4, "recommendation_id": recommendation_id,
            })
            assert approval.status_code == 201
            started = client.post(f"{path}/start-remediation", headers=APPROVER, json={
                "expected_version": 5, "recommendation_id": recommendation_id,
            })
            assert started.status_code == 200
            yield client, path, started.json()
        finally:
            with SessionLocal() as db:
                db.delete(db.get(Incident, incident_id))
                db.commit()


def report_for(incident):
    return {
        "expected_version": incident["version"],
        "recommendation_id": incident["recommendation_id"],
        "report_id": str(uuid4()),
    }


def test_synthetic_recovery_and_denials(remediating_incident):
    client, path, started = remediating_incident
    outcome_path = f"{path}/remediation-outcome"
    verification_path = f"{path}/verify-recovery"
    outcome = {**report_for(started), "outcome": "succeeded", "note": "Synthetic outcome recorded."}
    premature = {**report_for(started), "endpoint": ENDPOINT, "status_codes": [200, 200, 200]}
    assert client.post(verification_path, headers=ANALYST, json=premature).status_code == 409
    assert client.post(outcome_path, json=outcome).status_code == 401
    for headers in (VIEWER, ANALYST):
        assert client.post(outcome_path, headers=headers, json=outcome).status_code == 403
    assert client.post(outcome_path, headers=APPROVER, json={**outcome, "expected_version": 5}).status_code == 409
    mismatch = {**outcome, "recommendation_id": str(uuid4())}
    assert client.post(outcome_path, headers=APPROVER, json=mismatch).status_code == 409
    assert client.get(path, headers=VIEWER).json() == started

    response = client.post(outcome_path, headers=APPROVER, json=outcome)
    assert response.status_code == 200
    verifying = response.json()
    assert verifying["status"] == "VERIFYING" and verifying["version"] == 7
    outcome_record, = verifying["recovery_evidence"]
    assert outcome_record["created_at"]
    assert outcome_record == {
        "report_id": outcome["report_id"],
        "recommendation_id": outcome["recommendation_id"],
        "kind": "remediation_outcome",
        "result": "succeeded",
        "details": {"note": outcome["note"]},
        "actor": "local-approver",
        "created_at": outcome_record["created_at"],
    }
    assert verifying["lifecycle_events"][-1]["to_status"] == "VERIFYING"
    assert client.post(outcome_path, headers=APPROVER, json={**outcome, "expected_version": 7}).status_code == 409

    verification = {**report_for(verifying), "endpoint": ENDPOINT, "status_codes": [200]}
    assert client.post(verification_path, json=verification).status_code == 401
    for headers in (VIEWER, APPROVER):
        assert client.post(verification_path, headers=headers, json=verification).status_code == 403
    for invalid in (
        {"endpoint": "GET /unrelated"},
        {"recommendation_id": str(uuid4())},
        {"expected_version": 6},
    ):
        assert client.post(
            verification_path, headers=ANALYST, json={**verification, **invalid},
        ).status_code == 409
    assert client.get(path, headers=VIEWER).json() == verifying

    response = client.post(verification_path, headers=ANALYST, json=verification)
    assert response.status_code == 200
    inconclusive = response.json()
    assert inconclusive["status"] == "VERIFYING" and inconclusive["version"] == 8
    assert inconclusive["recovery_evidence"][-1]["result"] == "inconclusive"
    assert inconclusive["lifecycle_events"] == verifying["lifecycle_events"]
    duplicate = client.post(
        verification_path, headers=ANALYST, json={**verification, "expected_version": 8},
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"] == "Recovery report already recorded"
    assert client.get(path, headers=VIEWER).json() == inconclusive

    passed = {**report_for(inconclusive), "endpoint": ENDPOINT, "status_codes": [200, 201, 204]}
    response = client.post(verification_path, headers=ANALYST, json=passed)
    assert response.status_code == 200
    resolved = response.json()
    assert resolved["status"] == "RESOLVED" and resolved["version"] == 9
    assert resolved["audit_events"] == started["audit_events"]
    assert resolved["recovery_evidence"][:-1] == inconclusive["recovery_evidence"]
    assert resolved["recovery_evidence"][-1]["result"] == "passed"
    assert resolved["recovery_evidence"][-1]["details"] == {"endpoint": ENDPOINT, "status_codes": [200, 201, 204]}
    assert resolved["lifecycle_events"][-1]["to_status"] == "RESOLVED"
    assert client.post(
        verification_path, headers=ANALYST, json={**passed, **report_for(resolved)},
    ).status_code == 409
    assert client.get(path, headers=VIEWER).json() == resolved


@pytest.mark.parametrize("phase", ["remediation", "verification"])
def test_failed_synthetic_recovery_escalates(remediating_incident, phase):
    client, path, started = remediating_incident
    outcome = {**report_for(started), "outcome": "failed", "note": "Synthetic remediation reported as failed."}
    if phase == "remediation":
        response = client.post(f"{path}/remediation-outcome", headers=APPROVER, json=outcome)
        prior = started
    else:
        outcome_result = client.post(f"{path}/remediation-outcome", headers=APPROVER, json={
            **outcome, "outcome": "succeeded", "note": "Synthetic outcome reported as successful.",
        })
        assert outcome_result.status_code == 200
        prior = outcome_result.json()
        response = client.post(f"{path}/verify-recovery", headers=ANALYST, json={
            **report_for(prior), "endpoint": ENDPOINT, "status_codes": [200, 503, 200],
        })
    assert response.status_code == 200
    escalated = response.json()
    assert escalated["status"] == "ESCALATED"
    assert escalated["version"] == prior["version"] + 1
    assert escalated["recovery_evidence"][-1]["result"] == "failed"
    assert escalated["lifecycle_events"][-1]["to_status"] == "ESCALATED"
    assert escalated["audit_events"] == started["audit_events"]
    assert client.get(path, headers=VIEWER).json() == escalated


def postmortem_body(incident):
    return {
        "expected_version": incident["version"],
        "postmortem": {
            "verification_report_id": incident["recovery_evidence"][-1]["report_id"],
            "impact": "Synthetic checkout returned HTTP 500.",
            "root_cause": "Invalid synthetic checkout configuration.",
            "resolution": "Restored fixture and observed three successful responses.",
            "actions": [
                {"action": "Add regression test", "owner": "local-coordinator", "due_date": "2030-01-10"},
                {"action": "Check fixture", "owner": "local-analyst", "due_date": "2030-01-12"},
            ],
        },
    }


@pytest.fixture
def resolved_incident(remediating_incident):
    client, path, started = remediating_incident
    verifying = client.post(f"{path}/remediation-outcome", headers=APPROVER, json={
        **report_for(started), "outcome": "succeeded", "note": "Synthetic fixture restored.",
    }).json()
    assert verifying["status"] == "VERIFYING"
    assert client.post(f"{path}/postmortem", headers=ANALYST, json=postmortem_body(verifying)).status_code == 409
    assert client.get(path, headers=VIEWER).json() == verifying
    resolved = client.post(f"{path}/verify-recovery", headers=ANALYST, json={
        **report_for(verifying), "endpoint": ENDPOINT, "status_codes": [200, 201, 204],
    }).json()
    assert resolved["status"] == "RESOLVED" and resolved["postmortem"] is None
    return client, path, resolved


def test_postmortem_denials_preserve_incident(resolved_incident):
    client, path, resolved = resolved_incident
    body = postmortem_body(resolved)
    data = body["postmortem"]

    def deny(headers, payload, code):
        assert client.post(f"{path}/postmortem", headers=headers, json=payload).status_code == code
        assert client.get(path, headers=VIEWER).json() == resolved

    deny({}, body, 401)
    for role in (VIEWER, APPROVER, COMMANDER, COORD):
        deny(role, body, 403)
    deny(ANALYST, {**body, "expected_version": resolved["version"] - 1}, 409)
    deny(ANALYST, {"expected_version": resolved["version"]}, 422)
    for report_id in (str(uuid4()), resolved["recovery_evidence"][0]["report_id"]):
        deny(ANALYST, {**body, "postmortem": {**data, "verification_report_id": report_id}}, 409)
    for invalid in (
        {"impact": " "}, {"root_cause": ""}, {"resolution": " "}, {"actions": []},
        {"actions": [{**data["actions"][0], "owner": " "}]},
        {"actions": [{**data["actions"][0], "status": "UNKNOWN"}]},
    ):
        deny(ANALYST, {**body, "postmortem": {**data, **invalid}}, 422)


@pytest.mark.parametrize("missing", ["remediation_outcome", "recovery_verification"])
def test_resolved_label_alone_cannot_close(resolved_incident, missing):
    client, path, resolved = resolved_incident
    with SessionLocal() as db:
        incident = db.get(Incident, resolved["id"])
        db.delete(next(report for report in incident.recovery_evidence if report.kind == missing))
        db.commit()
    before = client.get(path, headers=VIEWER).json()
    assert client.post(f"{path}/postmortem", headers=ANALYST, json=postmortem_body(resolved)).status_code == 409
    assert client.get(path, headers=VIEWER).json() == before


@pytest.fixture
def prepared(resolved_incident):
    client, path, resolved = resolved_incident
    version = {"expected_version": resolved["version"]}
    assert client.post(f"{path}/close", headers=COMMANDER, json=version).status_code == 409
    assert client.get(path, headers=VIEWER).json() == resolved
    body = postmortem_body(resolved)
    response = client.post(f"{path}/postmortem", headers=ANALYST, json=body)
    assert response.status_code == 200, response.text
    saved = response.json()
    assert saved["status"] == "RESOLVED" and saved["version"] == resolved["version"] + 1
    assert saved["postmortem"]["actor"] == "local-analyst"
    assert saved["lifecycle_events"] == resolved["lifecycle_events"]
    assert client.post(f"{path}/postmortem", headers=ANALYST, json={
        **body, "expected_version": saved["version"],
    }).status_code == 409
    assert client.get(path, headers=VIEWER).json() == saved
    return client, path, saved


@pytest.mark.parametrize("headers,actor", [(COMMANDER, "local-incident-commander"), (COORD, "local-coordinator")])
def test_closure_roles_and_concurrency(prepared, headers, actor):
    client, path, saved = prepared
    body = {"expected_version": saved["version"]}

    def close(role):
        return client.post(f"{path}/close", headers=role, json=body)

    assert close({}).status_code == 401
    for role in (VIEWER, ANALYST, APPROVER):
        assert close(role).status_code == 403
    assert client.post(f"{path}/close", headers=headers, json={"expected_version": 1}).status_code == 409
    assert client.get(path, headers=VIEWER).json() == saved
    with ThreadPoolExecutor(max_workers=2) as workers:
        responses = list(workers.map(close, (headers, headers)))
    assert sorted(r.status_code for r in responses) == [200, 409]
    closed = next(r.json() for r in responses if r.status_code == 200)
    event = closed["lifecycle_events"][-1]
    assert event["actor"] == actor and event["from_status"] == "RESOLVED" and event["to_status"] == "CLOSED"
    assert closed == {
        **saved, "status": "CLOSED", "version": saved["version"] + 1,
        "lifecycle_events": [*saved["lifecycle_events"], event],
    }
    assert client.post(f"{path}/close", headers=headers, json={"expected_version": closed["version"]}).status_code == 409
    assert client.get(path, headers=VIEWER).json() == closed


def test_independent_actions_and_separation_of_duties(prepared):
    client, path, saved = prepared
    closed = client.post(f"{path}/close", headers=COMMANDER, json={"expected_version": saved["version"]}).json()
    assert closed["status"] == "CLOSED"
    base = "/api/v1/corrective-actions"
    params = {"incident_id": closed["id"], "status": "OPEN"}
    first, second = client.get(base, params=params, headers=COMMANDER).json()
    assert first["id"] == saved["postmortem"]["actions"][0]["id"]
    assert first["incident_id"] == closed["id"] and first["due_date"] == "2030-01-10"
    url = f"{base}/{first['id']}"

    def read():
        return client.get(url, headers=VIEWER).json()

    def send(operation, role, version, **data):
        return client.post(f"{url}/{operation}", headers=role, json={"expected_version": version, **data})

    accept = {"decision": "accepted", "note": "Regression test passed independently."}
    assert client.get(url).status_code == 401
    assert send("submit", COORD, 1, evidence="Too early").status_code == 409
    assert send("start", ANALYST, 1).status_code == 403
    assert send("verify", OTHER, 1, **accept).status_code == 409
    assert read() == first
    started = send("start", COORD, 1).json()
    assert started["status"] == "IN_PROGRESS"
    assert send("submit", COORD, 2, evidence=" ").status_code == 422
    assert send("submit", OTHER, 2, evidence="Wrong owner").status_code == 403
    assert send("assign", OTHER, 2, owner="local-analyst", due_date="2030-02-02").status_code == 409
    assert read() == started
    pending = send("submit", COORD, 2, evidence="First run").json()
    assert pending["completion_evidence"] == "First run"
    assert pending["status"] == "PENDING_VERIFICATION"
    for role in (VIEWER, ANALYST, APPROVER, COMMANDER, COORD):
        assert send("verify", role, 3, **accept).status_code == 403
        assert read() == pending
    assert send("verify", COORD, 3, actor="local-coordinator-2", **accept).status_code == 422
    assert send("verify", OTHER, 3, decision="accepted", note=" ").status_code == 422
    assert read() == pending
    rejected = send("verify", OTHER, 3, decision="rejected", note="Repeat with invalid input.").json()
    assert rejected["status"] == "IN_PROGRESS" and rejected["verified_by"] is None
    assert rejected["completion_evidence"] is None
    assert send("verify", OTHER, 4, **accept).status_code == 409
    retry = send("submit", COORD, 4, evidence="New test run").json()
    assert send("verify", OTHER, 3, **accept).status_code == 409
    assert read() == retry
    with ThreadPoolExecutor(max_workers=2) as workers:
        responses = list(workers.map(lambda role: send("verify", role, 5, **accept), (OTHER, OTHER)))
    assert sorted(r.status_code for r in responses) == [200, 409]
    done = read()
    assert done["status"] == "CLOSED" and done["version"] == 6
    assert done["completion_evidence"] == "New test run"
    assert done["verified_by"] == "local-coordinator-2" and done["verified_at"]
    assert done["events"][:3] == pending["events"]
    assert done["events"][3]["note"] == "Repeat with invalid input."
    assert len(done["events"]) == 6
    assert send("verify", OTHER, 6, **accept).status_code == 409
    assert read() == done
    assert client.get(base, params=params, headers=VIEWER).json() == [second]
    assert client.get(path, headers=VIEWER).json() == closed


def test_assignment_and_transaction_rollback(prepared):
    client, path, saved = prepared
    url = f"/api/v1/corrective-actions/{saved['postmortem']['actions'][1]['id']}"
    before = client.get(url, headers=VIEWER).json()
    body = {"expected_version": 1, "owner": "local-coordinator", "due_date": "2030-01-15"}
    assert client.post(f"{url}/assign", headers=COMMANDER, json=body).status_code == 403
    assert client.get(url, headers=VIEWER).json() == before

    def fail_insert(mapper, connection, target):
        raise RuntimeError("Synthetic history failure")

    for model, target, role, payload in (
        (ActionEvent, f"{url}/assign", COORD, body),
        (LifecycleEvent, f"{path}/close", COMMANDER, {"expected_version": saved["version"]}),
    ):
        event.listen(model, "before_insert", fail_insert)
        try:
            with pytest.raises(RuntimeError, match="Synthetic history failure"):
                client.post(target, headers=role, json=payload)
        finally:
            event.remove(model, "before_insert", fail_insert)
        assert client.get(url, headers=VIEWER).json() == before
        assert client.get(path, headers=VIEWER).json() == saved
    updated = client.post(f"{url}/assign", headers=COORD, json=body).json()
    assert updated["owner"] == body["owner"] and updated["version"] == 2
    assert client.post(f"{url}/start", headers=ANALYST, json={"expected_version": 2}).status_code == 403


def test_duplicate_coordinator_token_fails_closed(prepared, monkeypatch):
    client, path, saved = prepared
    monkeypatch.setattr(settings, "local_second_coordinator_token", settings.local_problem_coordinator_token)
    assert client.get("/api/local/me", headers=COORD).status_code == 401
    response = client.post(f"{path}/close", headers=COORD, json={"expected_version": saved["version"]})
    assert response.status_code == 401
    assert client.get(path, headers=VIEWER).json() == saved


def test_competing_recovery_reports_commit_one_outcome(remediating_incident):
    client, path, started = remediating_incident

    def outcome(result):
        return client.post(f"{path}/remediation-outcome", headers=APPROVER, json={
            **report_for(started), "outcome": result, "note": "Competing synthetic result",
        })

    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(outcome, ("succeeded", "failed")))
    assert sorted(r.status_code for r in results) == [200, 409]
    saved = client.get(path, headers=VIEWER).json()
    assert saved == next(r.json() for r in results if r.status_code == 200)
    report, = saved["recovery_evidence"]
    expected = {"succeeded": "VERIFYING", "failed": "ESCALATED"}[report["result"]]
    assert saved["status"] == expected
    assert saved["version"] == started["version"] + 1
    assert saved["lifecycle_events"][:-1] == started["lifecycle_events"]
    assert saved["lifecycle_events"][-1]["to_status"] == expected
    assert saved["audit_events"] == started["audit_events"]


def test_recovery_cannot_reuse_outcome_report_id(remediating_incident):
    client, path, started = remediating_incident
    outcome = {**report_for(started), "outcome": "succeeded", "note": "Synthetic success"}
    verifying = client.post(f"{path}/remediation-outcome", headers=APPROVER, json=outcome).json()
    assert verifying["status"] == "VERIFYING"
    replay = client.post(f"{path}/verify-recovery", headers=ANALYST, json={
        **report_for(verifying), "report_id": outcome["report_id"],
        "endpoint": ENDPOINT, "status_codes": [200, 200, 200],
    })
    assert replay.status_code == 409
    assert client.get(path, headers=VIEWER).json() == verifying


@pytest.mark.parametrize("phase", ["remediation", "verification"])
def test_resume_requires_new_approval_through_closure(remediating_incident, phase):
    client, path, started = remediating_incident

    def write(operation, role, **body):
        response = client.post(f"{path}/{operation}", headers=role, json=body)
        assert response.status_code == 200, response.text
        return response.json()

    failed = write("remediation-outcome", APPROVER, **report_for(started), note="Synthetic attempt",
                   outcome="failed" if phase == "remediation" else "succeeded")
    if phase == "verification":
        failed = write("verify-recovery", ANALYST, **report_for(failed), endpoint=ENDPOINT, status_codes=[503])
    assert failed["status"] == "ESCALATED"
    resumed = write("resume", COMMANDER, expected_version=failed["version"], reason="  Inspect dependency  ")
    assert resumed["status"] == "INVESTIGATING"
    assert resumed["version"] == failed["version"] + 1
    assert resumed["assigned_team"] == failed["assigned_team"]
    assert resumed["recommendation_id"] is resumed["recommendation_author"] is None
    with SessionLocal() as db:
        assert db.get(Incident, started["id"]).submitted_recommendation is None
    assert resumed["lifecycle_events"][:-1] == failed["lifecycle_events"]
    entry = resumed["lifecycle_events"][-1]
    assert entry["from_status"] == "ESCALATED" and entry["to_status"] == "INVESTIGATING"
    assert entry["actor"] == "local-incident-commander"
    assert entry["resume_reason"] == "Inspect dependency"
    assert client.get(path, headers=VIEWER).json() == resumed

    pending = write("submit-for-approval", ANALYST, expected_version=resumed["version"],
                    recommendation=started["recommendation"])
    old, new = started["recommendation_id"], pending["recommendation_id"]
    assert new and new != old
    for candidate in (old, new):
        denied = client.post(f"{path}/start-remediation", headers=APPROVER, json={
            "expected_version": pending["version"], "recommendation_id": candidate,
        })
        assert denied.status_code == 409
    assert client.get(path, headers=VIEWER).json() == pending
    approval = client.post(f"/api/incidents/{started['id']}/reviews", headers=APPROVER, json={
        "decision": "approved", "expected_version": pending["version"], "recommendation_id": new,
    })
    assert approval.status_code == 201
    approved = client.get(path, headers=VIEWER).json()
    assert client.post(f"{path}/start-remediation", headers=APPROVER, json={
        "expected_version": approved["version"], "recommendation_id": old,
    }).status_code == 409
    retry = write("start-remediation", APPROVER, expected_version=approved["version"], recommendation_id=new)
    verifying = write("remediation-outcome", APPROVER, **report_for(retry), outcome="succeeded", note="Restored")
    resolved = write("verify-recovery", ANALYST, **report_for(verifying), endpoint=ENDPOINT, status_codes=[200]*3)
    saved = write("postmortem", ANALYST, **postmortem_body(resolved))
    closed = write("close", COMMANDER, expected_version=saved["version"])
    assert closed["status"] == "CLOSED"
    assert closed["audit_events"] == [approval.json(), *failed["audit_events"]]
    assert closed["recovery_evidence"][:-2] == failed["recovery_evidence"]
    assert closed["lifecycle_events"][:len(resumed["lifecycle_events"])] == resumed["lifecycle_events"]


def test_resume_denials_rollback_and_race(remediating_incident):
    client, path, started = remediating_incident
    url = f"{path}/resume"
    body = {"expected_version": started["version"], "reason": "Investigate failure"}
    assert client.post(url, headers=COMMANDER, json=body).status_code == 409
    assert client.get(path, headers=VIEWER).json() == started
    failed = client.post(f"{path}/remediation-outcome", headers=APPROVER, json={
        **report_for(started), "outcome": "failed", "note": "Synthetic failure",
    }).json()
    assert client.post(url, headers=COMMANDER, json=body).status_code == 409
    body["expected_version"] = failed["version"]
    assert client.post(url, json=body).status_code == 401
    for role in (VIEWER, ANALYST, APPROVER, COORD):
        assert client.post(url, headers=role, json=body).status_code == 403
    for payload in ({"reason": "Missing version"}, {"expected_version": failed["version"]},
                    {**body, "reason": " \t"}, {**body, "reason": "x"*2001}, {**body, "actor": "other"}):
        assert client.post(url, headers=COMMANDER, json=payload).status_code == 422
    assert client.get(path, headers=VIEWER).json() == failed

    def fail_insert(mapper, connection, target):
        raise RuntimeError("Synthetic resume history failure")

    event.listen(LifecycleEvent, "before_insert", fail_insert)
    try:
        with pytest.raises(RuntimeError, match="Synthetic resume history failure"):
            client.post(url, headers=COMMANDER, json=body)
    finally:
        event.remove(LifecycleEvent, "before_insert", fail_insert)
    assert client.get(path, headers=VIEWER).json() == failed

    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts = [pool.submit(client.post, url, headers=COMMANDER, json=body) for _ in range(2)]
        assert sorted(attempt.result().status_code for attempt in attempts) == [200, 409]
    saved = client.get(path, headers=VIEWER).json()
    assert saved["version"] == failed["version"] + 1
    assert len(saved["lifecycle_events"]) == len(failed["lifecycle_events"]) + 1
    assert saved["lifecycle_events"][-1]["resume_reason"] == body["reason"]
