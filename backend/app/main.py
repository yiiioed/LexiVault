from __future__ import annotations

import secrets
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI

from .api.router import register_routes
from .core.exceptions import register_errors
from .core.middleware import install_middleware
from .core.static import FrontendStaticFiles
from .graph.runtime import GraphRuntime
from .services.auth_service import AccountStore
from .services.registry_service import Registry
from .storage.watcher import create_watcher


def create_app(data_dir: Path, frontend: Path | None = None):
    registry = Registry(data_dir)
    accounts = AccountStore(data_dir / "accounts.sqlite")
    token = secrets.token_urlsafe(32)
    graph_runtime = GraphRuntime(data_dir)
    base_lifespan, notify, start_watcher, listeners = create_watcher(registry)

    @asynccontextmanager
    async def lifespan(app):
        async with base_lifespan(app):
            stop_graph = graph_runtime.start_poll()
            try:
                yield
            finally:
                stop_graph()

    app = FastAPI(title="LexiVault local reading API", lifespan=lifespan)
    app.state.registry = registry
    app.state.accounts = accounts
    app.state.graph = graph_runtime
    register_errors(app)
    install_middleware(app, registry, accounts, token)
    register_routes(app, registry, accounts, token, notify, start_watcher, listeners)
    if frontend:
        app.mount("/", FrontendStaticFiles(directory=str(frontend), html=True), name="frontend")
    return app
