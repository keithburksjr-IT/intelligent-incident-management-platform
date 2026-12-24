from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import actions, closure, incidents, recovery, reviews
from .auth import LocalRole, local_role

app = FastAPI(title="Incident Management API", version="0.1.0")
for module in (actions, incidents, reviews, recovery, closure):
    app.include_router(module.router)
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
def get_local_role(role: LocalRole = Depends(local_role)) -> dict[str, LocalRole]:
    return {"role": role}
