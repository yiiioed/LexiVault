from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from .api.v1.auth import account_router
from .core.exceptions import register_errors
from .services.auth_service import AccountStore


def create_account_app(data_dir: Path, secure_cookies=True):
    """Deployable account-only service. It never opens any local paper workspace."""
    store = AccountStore(data_dir / "accounts.sqlite")
    app = FastAPI(title="LexiVault account service")
    app.state.accounts = store

    register_errors(app)

    @app.middleware("http")
    async def origin_check(request, call_next):
        origin = request.headers.get("origin")
        if (origin and origin != str(request.base_url).rstrip("/")) or request.headers.get(
            "sec-fetch-site"
        ) == "cross-site":
            return JSONResponse({"message": "拒绝跨站点账号请求。"}, status_code=403)
        if request.method not in {
            "GET",
            "HEAD",
            "OPTIONS",
        } and "application/json" not in request.headers.get("content-type", ""):
            return JSONResponse({"message": "账号接口仅接受 JSON 请求。"}, status_code=415)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    app.include_router(account_router(store, secure_cookies))
    return app
