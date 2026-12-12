from datetime import datetime, timezone

from sqlalchemy import select

from .database import SessionLocal
from .models import Evidence, Incident

REQUEST_ID = "req-demo-http-500-001"


def seed() -> None:
    with SessionLocal() as db:
        existing = db.scalar(select(Evidence).where(Evidence.request_id == REQUEST_ID))
        if existing:
            print(f"Seed incident already exists: {existing.incident_id}")
            return
        observed_at = datetime(2026, 12, 7, 15, 30, tzinfo=timezone.utc)
        incident = Incident(title="Checkout API returning HTTP 500", created_at=observed_at)
        incident.evidence.append(
            Evidence(
                request_id=REQUEST_ID,
                endpoint="POST /api/checkout",
                status_code=500,
                observed_at=observed_at,
            )
        )
        db.add(incident)
        db.commit()
        print(f"Seeded incident: {incident.id}")


if __name__ == "__main__":
    seed()
