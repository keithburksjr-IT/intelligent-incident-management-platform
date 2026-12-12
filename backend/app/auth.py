from hmac import compare_digest
from typing import Literal

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .database import settings

LocalRole = Literal["viewer", "analyst", "approver"]
bearer = HTTPBearer(auto_error=False)


def local_role(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> LocalRole:
    if credentials is not None:
        token = credentials.credentials.encode()
        configured_tokens: dict[LocalRole, str] = {
            "viewer": settings.local_viewer_token,
            "analyst": settings.local_analyst_token,
            "approver": settings.local_approver_token,
        }
        matches = [
            role for role, value in configured_tokens.items()
            if value and compare_digest(token, value.encode())
        ]
        if len(matches) == 1:
            return matches[0]
    raise HTTPException(
        status_code=401,
        detail="A valid local access token is required",
        headers={"WWW-Authenticate": "Bearer"},
    )


def require_approver(role: LocalRole = Depends(local_role)) -> None:
    if role != "approver":
        raise HTTPException(status_code=403, detail="Only approvers can record review decisions")


def require_analyst(role: LocalRole = Depends(local_role)) -> None:
    if role != "analyst":
        raise HTTPException(status_code=403, detail="This operation requires the analyst role")
