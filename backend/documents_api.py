"""Reading-domain routes: documents, PDF originals, notes, history and live workspace events."""
from __future__ import annotations

import asyncio
import tempfile
import time
from pathlib import Path

from fastapi import APIRouter, File, Form, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .auth_api import COOKIE
from .inspect_pdf import validate_pdf
from .storage import MAX_PDF, StoreError


class NoteInput(BaseModel):
    markdown: str = Field(max_length=2 * 1024 * 1024)
    expected_revision: str = Field(max_length=80)
    path: str | None = Field(default=None,max_length=1000)


class PositionInput(BaseModel):
    page: int = Field(ge=1)


def documents_router(registry, notify, accounts, token, listeners):
    router = APIRouter(tags=['reading'])

    @router.get("/api/workspaces/{workspace_id}/documents")
    def documents(workspace_id: str):
        return registry.get(workspace_id).documents()

    @router.post("/api/workspaces/{workspace_id}/imports", status_code=201)
    async def import_pdf(workspace_id: str, file: UploadFile = File(), document_id: str | None = Form(default=None),directory: str=Form(default="")):
        workspace = registry.get(workspace_id)
        try:
            data = await file.read(MAX_PDF + 1)
        finally:
            await file.close()
        if len(data) > MAX_PDF or not data.startswith(b"%PDF-"):
            raise StoreError("请选择不超过 50 MiB 的 PDF 原件。", 413 if len(data) > MAX_PDF else 400)
        def validate_and_ingest():
            with tempfile.TemporaryDirectory(prefix="import-", dir=registry.root) as temp:
                path = Path(temp) / "input.pdf"
                path.write_bytes(data)
                count = validate_pdf(path)
            return workspace.ingest(data, file.filename or "paper.pdf", count,document_id=document_id,directory=directory)
        result = await asyncio.to_thread(validate_and_ingest)
        await notify(workspace_id)
        return result

    @router.get("/api/workspaces/{workspace_id}/documents/{doc_id}/file")
    def original(workspace_id: str, doc_id: str, revision: str | None = None):
        path, document = registry.get(workspace_id).original(doc_id, revision)
        return FileResponse(path, media_type="application/pdf", filename=document["filename"], content_disposition_type="inline")

    @router.put("/api/workspaces/{workspace_id}/documents/{doc_id}/position")
    def position(workspace_id: str, doc_id: str, body: PositionInput):
        registry.get(workspace_id).set_position(doc_id, body.page)
        return {"saved": True}

    @router.get("/api/workspaces/{workspace_id}/documents/{doc_id}/note")
    def read_note(workspace_id: str, doc_id: str):
        return registry.get(workspace_id).note(doc_id)

    @router.put("/api/workspaces/{workspace_id}/documents/{doc_id}/note")
    async def save_note(workspace_id: str, doc_id: str, body: NoteInput):
        result = await asyncio.to_thread(registry.get(workspace_id).save_note, doc_id, body.markdown, body.expected_revision,body.path)
        await notify(workspace_id)
        return result

    @router.post("/api/workspaces/{workspace_id}/documents/{doc_id}/conflicts", status_code=201)
    def conflict_copy(workspace_id: str, doc_id: str, body: NoteInput):
        return registry.get(workspace_id).save_conflict(doc_id, body.markdown)

    @router.get("/api/workspaces/{workspace_id}/documents/{doc_id}/history")
    def history(workspace_id: str, doc_id: str):
        return registry.get(workspace_id).history(doc_id)

    @router.get("/api/workspaces/{workspace_id}/documents/{doc_id}/history/{revision}")
    def history_version(workspace_id: str, doc_id: str, revision: str):
        return registry.get(workspace_id).history_note(doc_id, revision)

    @router.websocket("/api/workspaces/{workspace_id}/events")
    async def events(websocket: WebSocket, workspace_id: str):
        origin = websocket.headers.get("origin")
        expected = f"{'https' if websocket.url.scheme == 'wss' else 'http'}://{websocket.headers.get('host')}"
        if websocket.cookies.get("lv_session") != token or (origin and origin != expected):
            await websocket.close(code=1008)
            return
        try:
            identity = await asyncio.to_thread(accounts.current, websocket.cookies.get(COOKIE))
            await asyncio.to_thread(registry.authorized, workspace_id, identity['id'] if identity else None)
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
                await asyncio.to_thread(registry.authorized, workspace_id, identity['id'])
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
