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
            assert created["status"] == "open"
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
            assert reloaded.json()["status"] == "open"
            assert reloaded.json()["audit_events"] == [saved]

        with SessionLocal() as db:
            assert [event.id for event in db.scalars(audit_query)] == [saved["id"]]
    finally:
        with SessionLocal() as db:
            db.delete(db.get(Incident, incident_id))
            db.commit()
