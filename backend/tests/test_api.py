from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.database import SessionLocal, settings
from app.main import app
from app.models import AuditEvent, Evidence, Incident


def test_create_list_and_retrieve_incident(monkeypatch):
    monkeypatch.setattr(settings, "local_viewer_token", "test-viewer")
    monkeypatch.setattr(settings, "local_analyst_token", "test-analyst")
    monkeypatch.setattr(settings, "local_approver_token", "test-approver")
    viewer = {"Authorization": "Bearer test-viewer"}
    analyst = {"Authorization": "Bearer test-analyst"}
    approver = {"Authorization": "Bearer test-approver"}
    payload = {
        "title": "Synthetic checkout failure",
        "request_id": f"req-test-{uuid4()}",
        "endpoint": "POST /api/checkout",
        "status_code": 500,
        "observed_at": "2026-12-11T12:00:00Z",
    }
    with TestClient(app) as client:
        path = "/api/v1/incidents"
        assert client.post(path, json=payload).status_code == 401
        assert client.post(path, json=payload, headers=viewer).status_code == 403
        assert client.post(path, json=payload, headers=approver).status_code == 403
        invalid = {**payload, "observed_at": "2026-12-11T12:00:00"}
        assert client.post(path, json=invalid, headers=analyst).status_code == 422
        response = client.post(path, json=payload, headers=analyst)
        assert response.status_code == 201
        created = response.json()
        incident_id = created["id"]
        try:
            assert created["status"] == "NEW"
            assert created["version"] == 1
            assert created["assigned_team"] is None
            assert created["lifecycle_events"] == []
            assert created["evidence"][0]["request_id"] == payload["request_id"]
            assert client.post(path, json=payload, headers=analyst).status_code == 409
            detail = f"{path}/{incident_id}"
            latest = "/api/incidents/latest"
            for read_path in (path, detail, latest):
                assert client.get(read_path).status_code == 401
            for headers in (viewer, analyst, approver):
                assert client.get(detail, headers=headers).json() == created
                assert client.get(latest, headers=headers).json() == created
                assert client.get(path, params={"limit": 1}, headers=headers).json() == [created]
            next_page = client.get(path, params={"limit": 1, "offset": 1}, headers=viewer).json()
            assert created not in next_page
            assert client.get(f"{path}/{uuid4()}", headers=viewer).status_code == 404

            assign_path = f"{detail}/assign"
            investigate_path = f"{detail}/investigate"
            skipped = client.post(investigate_path, json={"expected_version": 1}, headers=analyst)
            assert skipped.status_code == 409
            assert skipped.json()["detail"] == "Only ASSIGNED incidents can enter investigation"
            candidate = {"team": "Checkout Support", "expected_version": 1}
            assert client.post(assign_path, json=candidate).status_code == 401
            for headers in (viewer, approver):
                assert client.post(assign_path, json=candidate, headers=headers).status_code == 403
            assert client.post(assign_path, json={**candidate, "team": " "}, headers=analyst).status_code == 422
            assert client.post(assign_path, json={**candidate, "expected_version": 2}, headers=analyst).status_code == 409
            assert client.post(f"{path}/{uuid4()}/assign", json=candidate, headers=analyst).status_code == 404
            assert client.get(detail, headers=viewer).json() == created

            with ThreadPoolExecutor(max_workers=2) as workers:
                responses = list(workers.map(
                    lambda team: client.post(assign_path, json={**candidate, "team": team}, headers=analyst),
                    ("Checkout Support", "Platform Support"),
                ))
            assert sorted(response.status_code for response in responses) == [200, 409]
            assigned = next(response.json() for response in responses if response.status_code == 200)
            stale = next(response.json() for response in responses if response.status_code == 409)
            assert stale["detail"] == "Incident version is stale"
            assert assigned["status"] == "ASSIGNED"
            assert assigned["version"] == 2
            assert assigned["assigned_team"] in ("Checkout Support", "Platform Support")
            assert assigned["evidence"] == created["evidence"]
            assert assigned["audit_events"] == created["audit_events"]
            assert len(assigned["lifecycle_events"]) == 1
            event = assigned["lifecycle_events"][0]
            assert event["from_status"] == "NEW"
            assert event["to_status"] == "ASSIGNED"
            assert event["assigned_team"] == assigned["assigned_team"]
            assert event["actor"] == "local-analyst"
            assert event["created_at"]
            repeated = client.post(assign_path, json={**candidate, "expected_version": 2}, headers=analyst)
            assert repeated.status_code == 409
            assert repeated.json()["detail"] == "Only NEW incidents can be assigned"
            assert client.get(detail, headers=viewer).json() == assigned

            expected = {"expected_version": assigned["version"]}
            assert client.post(investigate_path, json=expected).status_code == 401
            for headers in (viewer, approver):
                assert client.post(investigate_path, json=expected, headers=headers).status_code == 403
            assert client.post(investigate_path, json={}, headers=analyst).status_code == 422
            stale = client.post(investigate_path, json={"expected_version": 1}, headers=analyst)
            assert stale.status_code == 409
            assert stale.json()["detail"] == "Incident version is stale"
            assert client.get(detail, headers=viewer).json() == assigned

            started = client.post(investigate_path, json=expected, headers=analyst)
            assert started.status_code == 200
            investigating = started.json()
            assert investigating["status"] == "INVESTIGATING"
            assert investigating["version"] == 3
            assert investigating["assigned_team"] == assigned["assigned_team"]
            assert investigating["evidence"] == assigned["evidence"]
            assert investigating["audit_events"] == assigned["audit_events"]
            assignment_event, investigation_event = investigating["lifecycle_events"]
            assert assignment_event == event
            assert investigation_event["created_at"]
            assert investigation_event == {
                "from_status": "ASSIGNED",
                "to_status": "INVESTIGATING",
                "assigned_team": assigned["assigned_team"],
                "actor": "local-analyst",
                "created_at": investigation_event["created_at"],
            }
            repeated = client.post(investigate_path, json={"expected_version": 3}, headers=analyst)
            assert repeated.status_code == 409
            assert repeated.json()["detail"] == "Only ASSIGNED incidents can enter investigation"
            assert client.get(detail, headers=viewer).json() == investigating
        finally:
            with SessionLocal() as db:
                db.delete(db.get(Incident, incident_id))
                db.commit()


def test_review_permissions_and_persistence(monkeypatch):
    monkeypatch.setattr(settings, "local_viewer_token", "test-viewer")
    monkeypatch.setattr(settings, "local_approver_token", "test-approver")
    monkeypatch.setattr(settings, "local_analyst_token", "test-analyst")
    request_id = f"req-test-{uuid4()}"
    with SessionLocal() as db:
        observed_at = datetime(2030, 12, 7, 15, 30, tzinfo=timezone.utc)
        incident = Incident(title="Test HTTP 500", created_at=observed_at)
        incident.evidence.append(
            Evidence(
                request_id=request_id,
                endpoint="POST /api/test",
                status_code=500,
                observed_at=observed_at,
            )
        )
        db.add(incident)
        db.commit()
        incident_id = incident.id

    path = f"/api/incidents/{incident_id}/reviews"
    payload = {"decision": "rejected", "note": "Evidence is insufficient."}
    viewer = {"Authorization": "Bearer test-viewer"}
    approver = {"Authorization": "Bearer test-approver"}
    audit_query = select(AuditEvent).where(AuditEvent.incident_id == incident_id)
    try:
        with TestClient(app) as client:
            assert client.get("/api/local/me", headers=viewer).json() == {"role": "viewer"}
            assert client.post(path, json=payload).status_code == 401
            assert client.post(path, json=payload, headers={"Authorization": "Bearer approver"}).status_code == 401
            assert client.post(path, json=payload, headers={**viewer, "X-Role": "approver"}).status_code == 403
            assert client.post(path, json=payload, headers={"Authorization": "Bearer test-analyst"}).status_code == 403
            with SessionLocal() as db:
                assert db.scalars(audit_query).all() == []

            response = client.post(path, json=payload, headers=approver)
            assert response.status_code == 201
            saved = response.json()
            assert saved["decision"] == "rejected"
            assert saved["note"] == payload["note"]
            assert saved["created_at"]

            reloaded = client.get("/api/incidents/latest", headers=viewer)
            assert reloaded.status_code == 200
            assert reloaded.json()["status"] == "NEW"
            assert reloaded.json()["audit_events"] == [saved]

        with SessionLocal() as db:
            assert [event.id for event in db.scalars(audit_query)] == [saved["id"]]
    finally:
        with SessionLocal() as db:
            db.delete(db.get(Incident, incident_id))
            db.commit()
