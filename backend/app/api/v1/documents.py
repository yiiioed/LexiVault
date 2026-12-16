"""Reading-domain routes: documents, PDF originals, notes, history and live workspace events."""

from __future__ import annotations

import asyncio
import time

from fastapi import (
    APIRouter,
    File,
    Form,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import FileResponse

from ...api.v1.notes import notes_router
from ...common.constants import MAX_PDF
from ...core.dependencies import COOKIE
from ...core.exceptions import StoreError
from ...schemas.documents import PositionInput
from ...services.document_service import import_pdf as import_document


def documents_router(registry, notify, accounts, token, listeners):
    router = APIRouter(tags=["reading"])

    @router.get("/api/workspaces/{workspace_id}/documents")
    def documents(workspace_id: str):
        return registry.get(workspace_id).documents()

    @router.post("/api/workspaces/{workspace_id}/imports", status_code=201)
    async def import_pdf(
        workspace_id: str,
        file: UploadFile = File(),
        document_id: str | None = Form(default=None),
        directory: str = Form(default=""),
    ):
        workspace = registry.get(workspace_id)
        try:
            data = await file.read(MAX_PDF + 1)
        finally:
            await file.close()
        result = await asyncio.to_thread(
            import_document, workspace, registry.root, data, file.filename, document_id, directory
        )
        await notify(workspace_id)
        return result

    @router.get("/api/workspaces/{workspace_id}/documents/{doc_id}/file")
    def original(workspace_id: str, doc_id: str, revision: str | None = None):
        path, document = registry.get(workspace_id).original(doc_id, revision)
        return FileResponse(
            path,
            media_type="application/pdf",
            filename=document["filename"],
            content_disposition_type="inline",
        )

    @router.put("/api/workspaces/{workspace_id}/documents/{doc_id}/position")
    def position(workspace_id: str, doc_id: str, body: PositionInput):
        registry.get(workspace_id).set_position(doc_id, body.page)
        return {"saved": True}

    router.include_router(notes_router(registry, notify))

    @router.websocket("/api/workspaces/{workspace_id}/events")
    async def events(websocket: WebSocket, workspace_id: str):
        origin = websocket.headers.get("origin")
        expected = (
            f"{'https' if websocket.url.scheme == 'wss' else 'http'}://{websocket.headers.get('host')}"
        )
        if websocket.cookies.get("lv_session") != token or (origin and origin != expected):
            await websocket.close(code=1008)
            return
        try:
            identity = await asyncio.to_thread(accounts.current, websocket.cookies.get(COOKIE))
            await asyncio.to_thread(
                registry.authorized, workspace_id, identity["id"] if identity else None
            )
        except StoreError:
            await websocket.close(code=1008)
            return
        await websocket.accept()
        queue = asyncio.Queue(maxsize=1)
        listeners.setdefault(workspace_id, set()).add(queue)
        last_sent = time.monotonic()
        try:
            while True:
                identity = await asyncio.to_thread(accounts.current, websocket.cookies.get(COOKIE))
                if not identity:
                    await websocket.close(code=1008)
                    break
                await asyncio.to_thread(registry.authorized, workspace_id, identity["id"])
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=1)
                except asyncio.TimeoutError:
                    if time.monotonic() - last_sent < 15:
                        continue
                    event = {"type": "heartbeat"}
                if not await asyncio.to_thread(accounts.current, websocket.cookies.get(COOKIE)):
                    await websocket.close(code=1008)
                    break
                await websocket.send_json(event)
                last_sent = time.monotonic()
        except (WebSocketDisconnect, RuntimeError, StoreError):
            pass
        finally:
            listeners[workspace_id].discard(queue)

    return router
