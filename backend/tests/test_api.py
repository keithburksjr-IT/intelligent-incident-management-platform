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

            submit_path = f"{detail}/submit-for-approval"
            recommendation = {
                "summary": "Inspect the checkout failure under the synthetic request ID.",
                "runbook_excerpt": "Match the request ID and verify the expected response in the simulator.",
            }
            skipped = client.post(
                submit_path, json={"expected_version": 2, "recommendation": recommendation}, headers=analyst,
            )
            assert skipped.status_code == 409
            assert skipped.json()["detail"] == "Only INVESTIGATING incidents can be submitted for approval"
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
                "resume_reason": None,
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

            submission = {"expected_version": 3, "recommendation": recommendation}
            assert client.post(submit_path, json=submission).status_code == 401
            for headers in (viewer, approver):
                assert client.post(submit_path, json=submission, headers=headers).status_code == 403
            assert client.post(submit_path, json={"expected_version": 3}, headers=analyst).status_code == 422
            blank_summary = {**submission, "recommendation": {**recommendation, "summary": " "}}
            assert client.post(submit_path, json=blank_summary, headers=analyst).status_code == 422
            stale = client.post(submit_path, json={**submission, "expected_version": 2}, headers=analyst)
            assert stale.status_code == 409
            assert stale.json()["detail"] == "Incident version is stale"
            assert client.get(detail, headers=viewer).json() == investigating

            competing = {**submission, "recommendation": {**recommendation, "summary": "Check checkout logs."}}
            with ThreadPoolExecutor(max_workers=2) as workers:
                responses = list(workers.map(
                    lambda payload: client.post(submit_path, json=payload, headers=analyst),
                    (submission, competing),
                ))
            assert sorted(response.status_code for response in responses) == [200, 409]
            winner = next(index for index, response in enumerate(responses) if response.status_code == 200)
            awaiting = responses[winner].json()
            assert awaiting["status"] == "AWAITING_APPROVAL"
            assert awaiting["version"] == 4
            assert awaiting["recommendation"] == (submission, competing)[winner]["recommendation"]
            assert awaiting["assigned_team"] == investigating["assigned_team"]
            assert awaiting["audit_events"] == investigating["audit_events"]
            assert awaiting["evidence"] == investigating["evidence"]
            assert awaiting["lifecycle_events"][:-1] == investigating["lifecycle_events"]
            approval_event = awaiting["lifecycle_events"][-1]
            assert approval_event["created_at"]
            assert approval_event == {
                "resume_reason": None,
                "from_status": "INVESTIGATING",
                "to_status": "AWAITING_APPROVAL",
                "assigned_team": awaiting["assigned_team"],
                "actor": "local-analyst",
                "created_at": approval_event["created_at"],
            }
            assert client.post(submit_path, json={**submission, "expected_version": 4}, headers=analyst).status_code == 409
            assert client.get(detail, headers=viewer).json() == awaiting
        finally:
            with SessionLocal() as db:
                db.delete(db.get(Incident, incident_id))
                db.commit()


def test_edit_and_archive_incident(monkeypatch):
    for role in ("viewer", "analyst", "approver"):
        monkeypatch.setattr(settings, f"local_{role}_token", f"test-{role}")
    viewer = {"Authorization": "Bearer test-viewer"}
    analyst = {"Authorization": "Bearer test-analyst"}
    approver = {"Authorization": "Bearer test-approver"}
    with TestClient(app) as client:
        created = client.post("/api/v1/incidents", headers=analyst, json={
            "title": "Synthetic title",
            "description": "Initial context",
            "request_id": f"req-test-{uuid4()}",
            "endpoint": "POST /api/test",
            "status_code": 500,
            "observed_at": "2026-12-11T12:00:00Z",
        })
        assert created.status_code == 201
        original = created.json()
        incident_id = original["id"]
        path = f"/api/v1/incidents/{incident_id}"
        try:
            replacement = {"title": "Updated title", "description": "Edited context", "expected_version": 1}
            for method, kwargs in (
                ("PUT", {"json": replacement}),
                ("PATCH", {"json": {"title": "Changed", "expected_version": 1}}),
                ("DELETE", {"params": {"expected_version": 1}}),
            ):
                assert client.request(method, path, **kwargs).status_code == 401
                assert client.request(method, path, headers=viewer, **kwargs).status_code == 403
                assert client.request(method, path, headers=approver, **kwargs).status_code == 403
            assert client.put(path, json={"title": "Missing description", "expected_version": 1}, headers=analyst).status_code == 422
            for body in ({"status": "ASSIGNED"}, {"title": None}, {}):
                assert client.patch(path, json={**body, "expected_version": 1}, headers=analyst).status_code == 422
            assert client.get(path, headers=viewer).json() == original

            replaced = client.put(path, json=replacement, headers=analyst)
            assert replaced.status_code == 200
            assert replaced.json() == {**original, "title": "Updated title", "description": "Edited context", "version": 2}
            assert client.delete(path, params={"expected_version": 1}, headers=analyst).status_code == 409
            assert client.patch(path, json={"description": "Stale", "expected_version": 1}, headers=analyst).status_code == 409
            patched = client.patch(path, json={"description": None, "expected_version": 2}, headers=analyst)
            assert patched.status_code == 200
            assert patched.json() == {**replaced.json(), "description": None, "version": 3}

            removed = client.delete(path, params={"expected_version": 3}, headers=analyst)
            assert removed.status_code == 204 and not removed.content
            assert client.get(path, headers=viewer).status_code == 404
            assert incident_id not in {item["id"] for item in client.get("/api/v1/incidents", headers=viewer).json()}
            assert client.delete(path, params={"expected_version": 4}, headers=analyst).status_code == 404
            assert client.post(f"{path}/assign", json={"team": "Checkout", "expected_version": 4}, headers=analyst).status_code == 404
            with SessionLocal() as db:
                archived = db.get(Incident, incident_id)
                assert archived.archived_at and archived.version == 4
                assert archived.evidence[0].request_id == original["evidence"][0]["request_id"]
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
    detail = f"/api/v1/incidents/{incident_id}"
    start_path = f"{detail}/start-remediation"
    viewer = {"Authorization": "Bearer test-viewer"}
    analyst = {"Authorization": "Bearer test-analyst"}
    approver = {"Authorization": "Bearer test-approver"}
    recommendation = {"summary": "Review checkout logs.", "runbook_excerpt": "Correlate the synthetic request ID."}
    audit_query = select(AuditEvent).where(AuditEvent.incident_id == incident_id)
    try:
        with TestClient(app) as client:
            assert client.get("/api/local/me", headers=viewer).json() == {"actor": "local-viewer", "roles": ["viewer"]}
            assert client.post(path, json={"decision": "approved"}, headers=approver).status_code == 422
            demo = {"decision": "approved", "expected_version": 1, "recommendation_id": str(uuid4())}
            assert client.post(path, json=demo, headers=approver).status_code == 409
            assert client.post(
                f"{detail}/assign", json={"team": "Checkout", "expected_version": 1}, headers=analyst,
            ).status_code == 200
            assert client.post(f"{detail}/investigate", json={"expected_version": 2}, headers=analyst).status_code == 200
            awaiting = client.post(
                f"{detail}/submit-for-approval",
                json={"expected_version": 3, "recommendation": recommendation},
                headers=analyst,
            )
            assert awaiting.status_code == 200
            before = awaiting.json()
            assert before["recommendation_author"] == "local-analyst"
            no_approval = client.post(start_path, headers=approver, json={
                "expected_version": before["version"], "recommendation_id": before["recommendation_id"],
            })
            assert no_approval.status_code == 409
            assert no_approval.json()["detail"] == "An approval matching the current recommendation is required"
            assert client.patch(
                detail, json={"title": "Edit while pending", "expected_version": before["version"]}, headers=analyst,
            ).status_code == 409
            assert client.delete(detail, params={"expected_version": before["version"]}, headers=analyst).status_code == 409
            payload = {
                "decision": "rejected", "note": "Evidence is insufficient.",
                "recommendation_id": before["recommendation_id"], "expected_version": before["version"],
            }
            assert client.post(path, json=payload).status_code == 401
            assert client.post(path, json=payload, headers={"Authorization": "Bearer approver"}).status_code == 401
            assert client.post(path, json=payload, headers={**viewer, "X-Role": "approver"}).status_code == 403
            assert client.post(path, json=payload, headers=analyst).status_code == 403
            assert client.post(path, json={**payload, "expected_version": 3}, headers=approver).status_code == 409
            assert client.post(path, json={**payload, "recommendation_id": str(uuid4())}, headers=approver).status_code == 409
            assert client.get(detail, headers=viewer).json() == before
            with SessionLocal() as db:
                assert db.scalars(audit_query).all() == []

            response = client.post(path, json=payload, headers=approver)
            assert response.status_code == 201
            saved = response.json()
            assert saved["decision"] == "rejected"
            assert saved["note"] == payload["note"]
            assert saved["recommendation_id"] == payload["recommendation_id"]
            assert saved["recommendation_snapshot"] == recommendation
            assert saved["actor"] == "local-approver"
            assert saved["recommendation_author"] == "local-analyst"
            assert saved["created_at"]

            rejected = client.get(detail, headers=viewer).json()
            assert rejected["status"] == "INVESTIGATING"
            assert rejected["version"] == 5
            assert rejected["recommendation_id"] is None
            assert rejected["recommendation_author"] is None
            assert rejected["audit_events"] == [saved]
            assert rejected["lifecycle_events"][:-1] == before["lifecycle_events"]
            assert rejected["lifecycle_events"][-1]["to_status"] == "INVESTIGATING"
            assert rejected["lifecycle_events"][-1]["actor"] == "local-approver"
            assert client.post(start_path, headers=approver, json={
                "expected_version": rejected["version"], "recommendation_id": saved["recommendation_id"],
            }).status_code == 409
            assert client.get(detail, headers=viewer).json() == rejected

            revised = {**recommendation, "summary": "Compare logs and health metrics."}
            resubmission = client.post(
                f"{detail}/submit-for-approval",
                json={"expected_version": 5, "recommendation": revised},
                headers=analyst,
            )
            assert resubmission.status_code == 200
            pending = resubmission.json()
            assert pending["recommendation_id"] != saved["recommendation_id"]
            assert client.post(
                path, json={**payload, "expected_version": 6}, headers=approver,
            ).status_code == 409
            assert client.get(detail, headers=viewer).json() == pending

            approval = {
                "decision": "approved", "recommendation_id": pending["recommendation_id"], "expected_version": 6,
            }
            with ThreadPoolExecutor(max_workers=2) as workers:
                responses = list(workers.map(
                    lambda body: client.post(path, json=body, headers=approver),
                    (approval, approval),
                ))
            assert sorted(response.status_code for response in responses) == [201, 409]
            recorded = next(response.json() for response in responses if response.status_code == 201)
            assert recorded["decision"] == "approved"
            assert recorded["recommendation_snapshot"] == revised
            assert recorded["recommendation_id"] == pending["recommendation_id"]
            approved = client.get(detail, headers=viewer).json()
            assert approved["status"] == "AWAITING_APPROVAL"
            assert approved["version"] == 7
            assert approved["lifecycle_events"] == pending["lifecycle_events"]
            assert approved["audit_events"] == [recorded, saved]
            duplicate = client.post(path, json={**approval, "expected_version": 7}, headers=approver)
            assert duplicate.status_code == 409
            assert duplicate.json()["detail"] == "Recommendation already has a decision"
            assert client.get(detail, headers=viewer).json() == approved

            start = {"expected_version": approved["version"], "recommendation_id": recorded["recommendation_id"]}
            assert client.post(start_path, json=start).status_code == 401
            for headers in (viewer, analyst):
                assert client.post(start_path, json=start, headers=headers).status_code == 403
            assert client.post(start_path, json={**start, "expected_version": 6}, headers=approver).status_code == 409
            assert client.post(
                start_path, json={**start, "recommendation_id": saved["recommendation_id"]}, headers=approver,
            ).status_code == 409
            assert client.get(detail, headers=viewer).json() == approved

            # Simulate changed stored content with the same ID to exercise the snapshot guard.
            with SessionLocal() as db:
                db.get(Incident, incident_id).submitted_recommendation = {**revised, "summary": "Changed content"}
                db.commit()
            changed = client.get(detail, headers=viewer).json()
            assert client.post(start_path, json=start, headers=approver).status_code == 409
            assert client.get(detail, headers=viewer).json() == changed
            with SessionLocal() as db:
                db.get(Incident, incident_id).submitted_recommendation = revised
                db.commit()

            with ThreadPoolExecutor(max_workers=2) as workers:
                responses = list(workers.map(
                    lambda body: client.post(start_path, json=body, headers=approver),
                    (start, start),
                ))
            assert sorted(response.status_code for response in responses) == [200, 409]
            remediating = next(response.json() for response in responses if response.status_code == 200)
            assert remediating["status"] == "REMEDIATING"
            assert remediating["version"] == 8
            assert remediating["audit_events"] == approved["audit_events"]
            assert remediating["recommendation_id"] == approved["recommendation_id"]
            assert remediating["recommendation"] == approved["recommendation"]
            assert remediating["evidence"] == approved["evidence"]
            assert remediating["lifecycle_events"][:-1] == approved["lifecycle_events"]
            transition = remediating["lifecycle_events"][-1]
            assert transition["created_at"]
            assert transition == {
                "resume_reason": None,
                "from_status": "AWAITING_APPROVAL",
                "to_status": "REMEDIATING",
                "assigned_team": approved["assigned_team"],
                "actor": "local-approver",
                "created_at": transition["created_at"],
            }
            assert client.post(start_path, json={**start, "expected_version": 8}, headers=approver).status_code == 409
            assert client.get(detail, headers=viewer).json() == remediating

        with SessionLocal() as db:
            assert {event.id for event in db.scalars(audit_query)} == {saved["id"], recorded["id"]}
    finally:
        with SessionLocal() as db:
            db.delete(db.get(Incident, incident_id))
            db.commit()
