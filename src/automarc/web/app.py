"""Uma aplicação e um ciclo de vida para as duas portas."""

import sys
from collections.abc import Callable
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.requests import HTTPConnection
from starlette.types import ASGIApp, Receive, Scope, Send

from automarc.config import Settings
from automarc.config_store import load_settings
from automarc.db import Repository
from automarc.mobile.session import MobileSession
from automarc.vision.pipeline import Search

from . import routes_capture, routes_export, routes_mobile, routes_records, routes_system
from .services import MAX_PHOTOS, Services

_MOBILE_API = {"/api/mobile/isbn", "/api/mobile/capture"}
_MOBILE = _MOBILE_API | {"/mobile", "/mobile/live", "/ws/mobile"}
_LOCAL = {"localhost", "127.0.0.1", "::1"}


def _assets() -> Path:
    root = getattr(sys, "_MEIPASS", None)
    if root is None:
        return Path(__file__).resolve().parent
    packaged = Path(root) / "automarc" / "web"
    return packaged if packaged.is_dir() else Path(root) / "web"


class LocalAccess:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] not in {"http", "websocket"}:
            return await self.app(scope, receive, send)
        conn = HTTPConnection(scope)
        s = conn.app.state.services
        path = scope["path"]
        local = conn.client is not None and conn.client.host in _LOCAL | {"testclient"}
        host = conn.url.hostname
        scheme = "https" if scope["scheme"] in ("https", "wss") else "http"
        origin = conn.headers.get("origin")
        allowed = origin is None or origin == f"{scheme}://{conn.headers.get('host')}"
        if path in _MOBILE or path.startswith("/static/"):
            allowed &= s.settings.mobile_enabled or local and path.startswith("/static/")
        else:
            allowed &= local and host in _LOCAL | {"testserver"}
        if not allowed:
            if scope["type"] == "websocket":
                return await send({"type": "websocket.close", "code": 1008})
            return await JSONResponse({"detail": "Acesso local restrito"}, 403)(
                scope, receive, send
            )
        if path in _MOBILE_API:
            try:
                routes_mobile.paired_batch(conn, s)
            except HTTPException as exc:
                return await JSONResponse({"detail": exc.detail}, exc.status_code)(
                    scope, receive, send
                )
        limit = MAX_PHOTOS if path.endswith("/photos") else s.settings.vision_max_bytes
        limit = max(limit, 1024 * 1024) + 1024 * 1024
        if scope["type"] == "http" and int(conn.headers.get("content-length", "0")) > limit:
            return await JSONResponse({"detail": "Corpo acima do limite"}, 413)(
                scope, receive, send
            )

        async def headers(message):
            if message["type"] == "http.response.start":
                message["headers"].extend(
                    [
                        (b"cache-control", b"no-store"),
                        (b"referrer-policy", b"no-referrer"),
                        (b"x-content-type-options", b"nosniff"),
                    ]
                )
            await send(message)

        async def bounded_receive():
            nonlocal limit
            message = await receive()
            if message["type"] == "http.request":
                limit -= len(message.get("body", b""))
                if limit < 0:
                    raise HTTPException(413, "Corpo acima do limite")
            return message

        await self.app(scope, bounded_receive, headers)


def create_app(
    settings: Settings | None = None,
    repo: Repository | None = None,
    *,
    search: Search | None = None,
    session: MobileSession | None = None,
    shutdown: Callable[[], None] | None = None,
) -> FastAPI:
    settings = load_settings(settings)
    services = Services(
        settings,
        repo or Repository(settings.db_path),
        session or MobileSession(settings),
        search,
        shutdown,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        try:
            yield
        finally:
            await services.close()

    app = FastAPI(title="AutoMARC 2.0", lifespan=lifespan)
    app.state.services = services
    app.add_middleware(LocalAccess)

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError):
        # Evita a inclusão de chaves, imagens e corpos de requisição nos erros.
        return JSONResponse(
            {"detail": [{"loc": err["loc"], "msg": err["msg"]} for err in exc.errors()]}, 422
        )

    @app.exception_handler(ValueError)
    async def invalid_data(request: Request, exc: ValueError):
        return JSONResponse(
            {"detail": str(exc) if type(exc) is ValueError else "Dados inválidos"}, 422
        )

    for module in (routes_system, routes_capture, routes_records, routes_mobile, routes_export):
        app.include_router(module.router)
    root = _assets()
    app.mount("/static", StaticFiles(directory=root / "static"), name="static")
    templates = Jinja2Templates(directory=root / "templates")

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    @app.get("/mobile", response_class=HTMLResponse, include_in_schema=False)
    @app.get("/mobile/live", response_class=HTMLResponse, include_in_schema=False)
    async def page(request: Request):
        names = {"/": "index.html", "/mobile": "mobile.html", "/mobile/live": "mobile_live.html"}
        return templates.TemplateResponse(request, names[request.url.path])

    return app
