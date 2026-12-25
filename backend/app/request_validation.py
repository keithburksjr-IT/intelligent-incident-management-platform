"""Bound HTTP bodies and reject malformed JSON before application writes."""

import json
from email.message import Message

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

MAX_BODY_BYTES = 1_048_576
MAX_DB_INT = 2_147_483_647


def is_json(headers: Headers) -> bool:
    # Match FastAPI's JSON parsing rules, including a missing Content-Type.
    content_type = headers.get("content-type")
    if not content_type:
        return True
    message = Message()
    message["content-type"] = content_type
    subtype = message.get_content_subtype()
    return message.get_content_maintype() == "application" and (
        subtype == "json" or subtype.endswith("+json")
    )


def validate_text(value: object) -> None:
    """Check JSON keys and values without changing otherwise valid Unicode."""
    pending = [value]
    while pending:
        item = pending.pop()
        if isinstance(item, str):
            if "\x00" in item:
                raise ValueError("Null character")
            item.encode("utf-8")  # strict encoding rejects lone surrogates
        elif isinstance(item, dict):
            pending.extend(item.keys())
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)


class RequestBodyValidation:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # Count actual ASGI bytes, not a possibly absent or misleading
        # Content-Length. Never hand a partial body to a mutating endpoint.
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(body) + len(chunk) > MAX_BODY_BYTES:
                response = JSONResponse({"detail": "Request body exceeds 1048576 bytes"}, status_code=413)
                await response(scope, receive, send)
                return
            body.extend(chunk)
            if not message.get("more_body", False):
                break

        if body and is_json(Headers(scope=scope)):
            try:
                validate_text(json.loads(body))
            except (ValueError, RecursionError):
                response = JSONResponse({"detail": "Malformed JSON or invalid text"}, status_code=422)
                await response(scope, receive, send)
                return

        delivered = False

        async def replay() -> dict:
            nonlocal delivered
            if delivered:
                return await receive()
            delivered = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        await self.app(scope, replay, send)


def safe_error_part(value: object) -> str:
    # An extra-field name can itself be attacker-controlled and very long.
    part = str(value)
    if len(part) > 100:
        return "[redacted]"
    return part.encode("utf-8", errors="replace").decode("utf-8").replace("\x00", "")


async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    # FastAPI's default handler echoes input and ctx, which can contain
    # malformed values or nearly a whole request. Keep bounded field hints.
    errors = [
        {
            "loc": [safe_error_part(part) if isinstance(part, str) else part for part in error["loc"][:10]],
            "msg": safe_error_part(error["msg"]),
            "type": safe_error_part(error["type"]),
        }
        for error in exc.errors()[:10]
    ]
    return JSONResponse({"detail": errors}, status_code=422)
