from fastapi import Depends, FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware

from . import actions, closure, incidents, recovery, reviews
from .auth import LocalRole, Principal, principal
from .request_validation import RequestBodyValidation, validation_error

app = FastAPI(title="Incident Management API", version="0.1.0")
for module in (actions, incidents, reviews, recovery, closure):
    app.include_router(module.router)
app.add_exception_handler(RequestValidationError, validation_error)
app.add_middleware(RequestBodyValidation)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/local/me")
def get_local_account(user: Principal = Depends(principal)) -> dict[str, str | list[LocalRole]]:
    return {"actor": user.actor, "roles": sorted(user.roles)}
