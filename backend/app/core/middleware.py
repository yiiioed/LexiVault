from __future__ import annotations

import asyncio
import logging

from fastapi import Request
from fastapi.responses import JSONResponse, RedirectResponse

from ..core.dependencies import COOKIE
from ..core.exceptions import StoreError

logger = logging.getLogger(__name__)


def install_middleware(app, registry, accounts, token):
    @app.middleware("http")
    async def local_only(request: Request, call_next):
        host = request.url.hostname
        if host not in {"localhost", "127.0.0.1", "::1", "testserver"}:
            return JSONResponse({"message": "仅允许本机访问。"}, status_code=403)
        if request.url.path.startswith("/api/"):
            origin = request.headers.get("origin")
            if (origin and origin != str(request.base_url).rstrip("/")) or request.headers.get(
                "sec-fetch-site"
            ) == "cross-site":
                return JSONResponse({"message": "拒绝跨站点请求。"}, status_code=403)
            if request.url.path != "/api/session":
                if request.cookies.get("lv_session") != token:
                    return JSONResponse({"message": "本地会话已失效，请刷新页面。"}, status_code=401)
                if (
                    request.method not in {"GET", "HEAD"}
                    and request.headers.get("x-lexivault-token") != token
                ):
                    return JSONResponse({"message": "请求缺少本地会话校验。"}, status_code=403)
        identity = None
        page = (
            request.url.path == "/"
            or request.url.path.endswith(".html")
            or request.url.path in {"/docs", "/redoc", "/openapi.json"}
        )
        api = request.url.path.startswith("/api/")
        if page or api:
            identity = await asyncio.to_thread(accounts.current, request.cookies.get(COOKIE))
            request.state.user = identity
        public_api = request.url.path in {
            "/api/session",
            "/api/auth/register",
            "/api/auth/login",
            "/api/auth/me",
            "/api/auth/logout",
            "/api/auth/email-code",
            "/api/auth/password-reset",
            "/api/auth/password-reset/confirm",
        }
        if (api and not public_api) or (page and request.url.path != "/index.html"):
            if not identity:
                if page:
                    response = RedirectResponse("/index.html", status_code=303)
                else:
                    response = JSONResponse(
                        {"message": "请先登录账号。", "code": "loginRequired"}, status_code=401
                    )
                response.headers["Cache-Control"] = "no-store"
                return response
        if api and identity and not public_api:
            expected_user = request.headers.get("x-lexivault-user")
            if expected_user and expected_user != identity["id"]:
                return JSONResponse(
                    {"message": "账号已切换，请重新打开页面。", "code": "accountChanged"},
                    status_code=401,
                    headers={"Cache-Control": "no-store"},
                )
            parts = request.url.path.strip("/").split("/")
            if len(parts) >= 3 and parts[:2] == ["api", "workspaces"] and parts[2] != "choose":
                try:
                    await asyncio.to_thread(registry.authorized, parts[2], identity["id"])
                except StoreError as error:
                    return JSONResponse(
                        {"message": error.message, **error.details},
                        status_code=error.status,
                        headers={"Cache-Control": "no-store"},
                    )
        try:
            response = await call_next(request)
        except Exception:
            logger.exception("Local request failed")
            return JSONResponse(
                {"message": "操作未完成，请检查文件权限、磁盘空间或服务日志。"}, status_code=500
            )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        elif page:
            response.headers["Cache-Control"] = "no-store"
        elif request.url.path.endswith((".js", ".mjs")):
            response.headers["Cache-Control"] = "no-cache"
        return response
