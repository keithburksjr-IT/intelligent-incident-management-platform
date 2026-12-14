from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.database import SessionLocal, settings
from app.main import app
from app.models import Incident

ANALYST = {"Authorization": "Bearer test-analyst"}
APPROVER = {"Authorization": "Bearer test-approver"}
VIEWER = {"Authorization": "Bearer test-viewer"}
ENDPOINT = "POST /api/checkout"


@pytest.fixture
def remediating_incident(monkeypatch):
    for role in ("viewer", "analyst", "approver"):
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
