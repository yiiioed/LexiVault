from __future__ import annotations

from fastapi import Request
from fastapi.responses import JSONResponse, RedirectResponse

from ..api.v1.auth import account_router
from ..api.v1.catalog import catalog_router
from ..api.v1.discovery import discovery_router
from ..api.v1.documents import documents_router
from ..api.v1.files import files_router
from ..api.v1.graph import graph_router
from ..api.v1.models import models_router
from ..api.v1.plans import plan_router
from ..api.v1.workspace import workspace_router


def register_routes(app, registry, accounts, token, notify, start_watcher, listeners):
    @app.get("/api/session")
    def session(request: Request):
        identity = request.state.user
        response = JSONResponse(
            {
                "token": token,
                "user_id": identity["id"] if identity else None,
                "data_dir": str(registry.root) if identity else "",
            }
        )
        response.set_cookie("lv_session", token, httponly=True, samesite="strict")
        return response

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    app.include_router(account_router(accounts))
    app.include_router(models_router(accounts, registry))
    app.include_router(catalog_router(registry))
    app.include_router(discovery_router(registry, notify, accounts))
    app.include_router(workspace_router(registry, start_watcher))
    app.include_router(plan_router(registry))
    app.include_router(files_router(registry))
    app.include_router(documents_router(registry, notify, accounts, token, listeners))
    app.include_router(graph_router(app.state.graph))

    @app.get("/")
    def index():
        return RedirectResponse("/home.html")
