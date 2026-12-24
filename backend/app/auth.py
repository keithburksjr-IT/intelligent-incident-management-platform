from dataclasses import dataclass
from hmac import compare_digest
from typing import Literal

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .database import settings

LocalRole = Literal["viewer", "analyst", "approver", "incident_commander", "problem_coordinator"]
bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class Principal:
    actor: str
    role: LocalRole


def principal(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> Principal:
    if credentials is not None:
        token = credentials.credentials.encode()
        accounts = {
            Principal("local-viewer", "viewer"): settings.local_viewer_token,
            Principal("local-analyst", "analyst"): settings.local_analyst_token,
            Principal("local-approver", "approver"): settings.local_approver_token,
            Principal("local-incident-commander", "incident_commander"): settings.local_incident_commander_token,
            Principal("local-coordinator", "problem_coordinator"): settings.local_problem_coordinator_token,
            Principal("local-coordinator-2", "problem_coordinator"): settings.local_second_coordinator_token,
        }
        matches = [user for user, value in accounts.items() if value and compare_digest(token, value.encode())]
        if len(matches) == 1:
            return matches[0]
    raise HTTPException(
        status_code=401,
        detail="A valid local access token is required",
        headers={"WWW-Authenticate": "Bearer"},
    )


def local_role(user: Principal = Depends(principal)) -> LocalRole:
    return user.role


def require_closer(user: Principal = Depends(principal)) -> Principal:
    if user.role not in {"incident_commander", "problem_coordinator"}:
        raise HTTPException(403, "Incident Commander or Problem Coordinator required")
    return user


def require_coordinator(user: Principal = Depends(principal)) -> Principal:
    if user.role != "problem_coordinator":
        raise HTTPException(403, "Problem Coordinator required")
    return user


def require_approver(role: LocalRole = Depends(local_role)) -> None:
    if role != "approver":
        raise HTTPException(status_code=403, detail="Only approvers can record review decisions")


def require_analyst(role: LocalRole = Depends(local_role)) -> None:
    if role != "analyst":
        raise HTTPException(status_code=403, detail="This operation requires the analyst role")
