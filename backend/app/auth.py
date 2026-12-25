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
    roles: frozenset[LocalRole]


def principal(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> Principal:
    if credentials is not None:
        token = credentials.credentials.encode()
        accounts = {
            Principal("local-viewer", frozenset({"viewer"})): settings.local_viewer_token,
            Principal("local-analyst", frozenset({"analyst"})): settings.local_analyst_token,
            Principal("local-approver", frozenset({"approver"})): settings.local_approver_token,
            Principal("local-incident-commander", frozenset({"incident_commander"})): settings.local_incident_commander_token,
            Principal("local-coordinator", frozenset({"problem_coordinator"})): settings.local_problem_coordinator_token,
            Principal("local-coordinator-2", frozenset({"problem_coordinator"})): settings.local_second_coordinator_token,
        }
        matches = [user for user, value in accounts.items() if value and compare_digest(token, value.encode())]
        if len(matches) == 1:
            return matches[0]
    raise HTTPException(
        status_code=401,
        detail="A valid local access token is required",
        headers={"WWW-Authenticate": "Bearer"},
    )


def require_closer(user: Principal = Depends(principal)) -> Principal:
    if not user.roles.intersection({"incident_commander", "problem_coordinator"}):
        raise HTTPException(403, "Incident Commander or Problem Coordinator required")
    return user


def require_coordinator(user: Principal = Depends(principal)) -> Principal:
    if "problem_coordinator" not in user.roles:
        raise HTTPException(403, "Problem Coordinator required")
    return user


def require_approver(user: Principal = Depends(principal)) -> Principal:
    if "approver" not in user.roles:
        raise HTTPException(status_code=403, detail="Only approvers can record review decisions")
    return user


def require_analyst(user: Principal = Depends(principal)) -> Principal:
    if "analyst" not in user.roles:
        raise HTTPException(status_code=403, detail="This operation requires the analyst role")
    return user


def require_commander(user: Principal = Depends(principal)) -> Principal:
    if "incident_commander" not in user.roles:
        raise HTTPException(403, "Incident Commander required")
    return user
