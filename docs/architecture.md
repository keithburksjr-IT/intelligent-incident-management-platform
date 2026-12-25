# Local architecture

React displays the latest incident and records reviews. Postman exercises
the full lifecycle. Both are clients of the same FastAPI application.

```mermaid
flowchart LR
    UI[React] -->|Bearer token and JSON| API[FastAPI]
    PM[Postman] -->|Bearer token and JSON| API
    API --> Auth[Identity and role checks]
    Auth --> Routes[Workflow routers]
    Routes -->|SQLAlchemy transaction| DB[(PostgreSQL)]
    Seed[Synthetic seed] --> DB
    Migration[Alembic] --> DB
```

## Request boundaries

Clients supply input and expected versions. [Authentication](../backend/app/auth.py)
derives the actor and role set from the server's configured accounts. Each
local account has one role. Extra and multi-role accounts exist only in tests.
A client cannot choose
an actor in the request body. Tokens are local demo credentials. A person
with both coordinator tokens can act as either account. Keep the server on
loopback and credentials out of version control.

[main.py](../backend/app/main.py) assembles the application and exposes health
and local account lookup (actor and roles). The routers own the following operations.

| Module | Responsibility |
| --- | --- |
| [incidents](../backend/app/incidents.py) | Create, list, read, edit, archive, assign, investigate and submit proposals |
| [policy](../backend/app/policy.py) | Validate classification, choose a team and calculate priority |
| [routing](../backend/app/routing.py) | Store the decision, evaluate deadlines and record SLA escalations |
| [reviews](../backend/app/reviews.py) | Record decisions and validate approval against the current snapshot |
| [recovery](../backend/app/recovery.py) | Enter remediation, record observations, resume escalated investigations and check resolution proof |
| [closure](../backend/app/closure.py) | Save postmortems and close verified incidents |
| [actions](../backend/app/actions.py) | Manage independently versioned work and its event history |

[incident_store](../backend/app/incident_store.py) shares incident reads,
serialization, row locks and conditional transitions. [Schemas](../backend/app/schemas.py)
define wire formats. [Models](../backend/app/models.py) describe PostgreSQL
records. The local seed and migrations connect directly with database access.
They are trusted maintenance operations outside the HTTP authorization boundary.

## Trace a decision

1. React loads the incident and sends its ID, current version, recommendation
   ID, decision and note to `POST /api/incidents/{id}/reviews`.
2. FastAPI checks the approver token. The handler locks the active incident
   and verifies its version, pending state, recommendation identity and that
   there is no existing decision. It refuses self-review and approval of a
   pending submission with an unknown historical author.
3. The transaction records the authenticated reviewer, recommendation author
   and proposal snapshot and increments the version. Rejection also records
   the return to investigation and clears the active proposal, ID and author.
   Approval leaves the state unchanged.
4. A later GET reloads the review from PostgreSQL. Starting remediation checks
   the bound approval again, including a nonblank reviewer independent of a
   known author. The server records synthetic evidence only.

Routes that use `transition_incident` own the commit, including both callers
of `route_new`. State changes and their events share one database transaction. Conditional
updates or a row lock plus source and version checks prevent competing writes
from both succeeding. Database checks reject invalid persisted values, but
they cannot authenticate a person or guarantee the order of separate rows.
No external queue, model or execution service participates in this flow.

See [decisions](decisions.md) and [specification reference](specification.md).
