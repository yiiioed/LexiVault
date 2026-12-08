from __future__ import annotations

import asyncio
import logging
import secrets
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse
from .static import FrontendStaticFiles
from watchfiles import awatch

from .storage import NOTE_HEADER, Registry, StoreError, atomic_write, within
from .accounts import AccountStore
from .auth_api import COOKIE, account_router
from .catalog_api import catalog_router
from .discovery_api import discovery_router
from .workspace_api import workspace_router
from .plans_api import plan_router
from .files_api import files_router
from .documents_api import documents_router


def create_app(data_dir: Path, frontend: Path | None = None):
    registry = Registry(data_dir)
    accounts = AccountStore(data_dir / 'accounts.sqlite')
    token = secrets.token_urlsafe(32)
    watchers = {}
    listeners = {}
    note_versions = {}

    async def notify(workspace_id):
        for queue in tuple(listeners.get(workspace_id, set())):
            if queue.empty():
                queue.put_nowait({"type": "workspace_changed"})

    def observe(workspace):
        changed = False
        for document in workspace.documents():
            key = (workspace.id, document["id"])
            try:
                note = workspace.note(document["id"])
                old = note_versions.get(key)
                if old and old["revision"] != note["revision"]:
                    changed = True
                    if not old["missing"] and old["revision"]!="uncreated":
                        path = within(workspace.root, f".lexivault/history/notes/{document['id']}/{old['revision']}.md")
                        if not path.exists():
                            atomic_write(path, (NOTE_HEADER.format(id=document["id"]) + old["markdown"]).encode("utf-8"))
                note_versions[key] = note
            except (StoreError, OSError):
                # Notify clients so invalid encoding/deletions are visible, never replace drafts.
                changed = True
        return changed

    async def watch(workspace):
        await asyncio.to_thread(observe, workspace)
        try:
            async for changes in awatch(str(workspace.root),
                                        debounce=150, rust_timeout=1500, yield_on_timeout=True):
                changed = await asyncio.to_thread(observe, workspace)
                visible_changes=[change for change in changes if ".lexivault" not in Path(change[1]).relative_to(workspace.root).parts]
                if changed or visible_changes:
                    await notify(workspace.id)
        except asyncio.CancelledError:
            raise
        except Exception:
            logging.exception("Workspace watcher stopped")
            for queue in listeners.get(workspace.id, set()):
                if queue.empty():
                    queue.put_nowait({"type": "watcher_error"})

    def start_watcher(workspace):
        if workspace.id not in watchers:
            watchers[workspace.id] = asyncio.create_task(watch(workspace))

    @asynccontextmanager
    async def lifespan(app):
        for workspace in registry.items.values():
            start_watcher(workspace)
        yield
        for task in watchers.values():
            task.cancel()
        for task in watchers.values():
            with suppress(asyncio.CancelledError):
                await task

    app = FastAPI(title="LexiVault local reading API", lifespan=lifespan)
    app.state.registry = registry
    app.state.accounts = accounts

    @app.exception_handler(StoreError)
    async def store_error(request, error):
        return JSONResponse({"message": error.message, **error.details}, status_code=error.status)

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        host = request.url.hostname
        if host not in {"localhost", "127.0.0.1", "::1", "testserver"}:
            return JSONResponse({"message": "仅允许本机访问。"}, status_code=403)
        if request.url.path.startswith("/api/"):
            origin = request.headers.get("origin")
            if (origin and origin != str(request.base_url).rstrip("/")) or request.headers.get("sec-fetch-site") == "cross-site":
                return JSONResponse({"message": "拒绝跨站点请求。"}, status_code=403)
            if request.url.path != "/api/session":
                if request.cookies.get("lv_session") != token:
                    return JSONResponse({"message": "本地会话已失效，请刷新页面。"}, status_code=401)
                if request.method not in {"GET", "HEAD"} and request.headers.get("x-lexivault-token") != token:
                    return JSONResponse({"message": "请求缺少本地会话校验。"}, status_code=403)
        identity = None
        page = request.url.path == '/' or request.url.path.endswith('.html') or request.url.path in {'/docs','/redoc','/openapi.json'}
        api = request.url.path.startswith('/api/')
        if page or api:
            identity = await asyncio.to_thread(accounts.current, request.cookies.get(COOKIE))
            request.state.user = identity
        public_api = request.url.path in {
            '/api/session','/api/auth/register','/api/auth/login','/api/auth/me','/api/auth/logout',
            '/api/auth/email-code','/api/auth/password-reset','/api/auth/password-reset/confirm',
        }
        if (api and not public_api) or (page and request.url.path != '/index.html'):
            if not identity:
                if page:
                    response = RedirectResponse('/index.html', status_code=303)
                else:
                    response = JSONResponse({'message':'请先登录账号。','code':'loginRequired'}, status_code=401)
                response.headers['Cache-Control'] = 'no-store'
                return response
        if api and identity and not public_api:
            expected_user = request.headers.get('x-lexivault-user')
            if expected_user and expected_user != identity['id']:
                return JSONResponse({'message':'账号已切换，请重新打开页面。','code':'accountChanged'}, status_code=401, headers={'Cache-Control':'no-store'})
            parts = request.url.path.strip('/').split('/')
            if len(parts) >= 3 and parts[:2] == ['api','workspaces'] and parts[2] != 'choose':
                try:
                    await asyncio.to_thread(registry.authorized, parts[2], identity['id'])
                except StoreError as error:
                    return JSONResponse({'message':error.message, **error.details}, status_code=error.status, headers={'Cache-Control':'no-store'})
        try:
            response = await call_next(request)
        except Exception:
            logging.exception("Local request failed")
            return JSONResponse({"message": "操作未完成，请检查文件权限、磁盘空间或服务日志。"}, status_code=500)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        elif page:
            response.headers['Cache-Control'] = 'no-store'
        elif request.url.path.endswith(('.js','.mjs')):
            response.headers['Cache-Control'] = 'no-cache'
        return response

    @app.get("/api/session")
    def session(request: Request):
        identity = request.state.user
        response = JSONResponse({"token": token, "user_id": identity['id'] if identity else None,
                                 "data_dir": str(registry.root) if identity else ''})
        response.set_cookie("lv_session", token, httponly=True, samesite="strict")
        return response

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    app.include_router(account_router(accounts))
    app.include_router(catalog_router(registry))
    app.include_router(discovery_router(registry, notify, accounts))
    app.include_router(workspace_router(registry, start_watcher))
    app.include_router(plan_router(registry))
    app.include_router(files_router(registry))
    app.include_router(documents_router(registry, notify, accounts, token, listeners))

    @app.get("/")
    def index():
        return RedirectResponse("/home.html")

    if frontend:
        app.mount("/", FrontendStaticFiles(directory=str(frontend), html=True), name="frontend")
    return app
