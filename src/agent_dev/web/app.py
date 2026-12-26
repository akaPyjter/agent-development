"""The panel. It shows runs, records your decisions and edits settings. It runs no agent."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from agent_dev.web.routes import router

STATIC = Path(__file__).parent / "static"
READ_METHODS = {"GET", "HEAD"}
PAGE_POLICY = (
    "default-src 'none'; style-src 'self'; img-src 'self'; frame-src 'self'; "
    "form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
)


class OwnOriginMiddleware:
    """Only the panel's own address may talk to it, and only its own pages may change things.

    The port is part of the check: the application under test also runs on localhost.
    """

    def __init__(self, app: ASGIApp, port: int) -> None:
        self.app = app
        self.hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        self.origins = {f"http://{host}" for host in self.hosts}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        if headers.get("host") not in self.hosts:
            await PlainTextResponse("Invalid host", status_code=400)(scope, receive, send)
            return
        if scope["method"] not in READ_METHODS and headers.get("origin") not in self.origins:
            await PlainTextResponse("Invalid origin", status_code=403)(scope, receive, send)
            return

        async def send_with_policy(message: Message) -> None:
            if message["type"] == "http.response.start":
                response = MutableHeaders(scope=message)
                response.setdefault("content-security-policy", PAGE_POLICY)
                response.setdefault("x-content-type-options", "nosniff")
                # not "no-referrer": browsers then send `Origin: null` with our own forms
                response.setdefault("referrer-policy", "same-origin")
            await send(message)

        await self.app(scope, receive, send_with_policy)


def create_app(port: int) -> FastAPI:
    app = FastAPI(title="agent-dev", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.spawned = {}  # run id -> when a worker was last started
    app.add_middleware(OwnOriginMiddleware, port=port)
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    app.include_router(router)
    return app
