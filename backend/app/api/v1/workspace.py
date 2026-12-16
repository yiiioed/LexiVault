"""Workspace registration and workspace-owned conversations, independent of browser and account identity."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ...schemas.workspace import AssistantInput, WorkspaceInput
from ...services.assistant_service import read_state, save_state
from ...services.project_materials import locate_source
from ...utils.folder_picker import select_workspace_directory


def workspace_router(registry, start_watcher):
    router = APIRouter(tags=["workspace"])

    @router.get("/api/workspace/current")
    def current(request: Request):
        return registry.current(request.state.user["id"])

    @router.get("/api/workspaces")
    def workspaces(request: Request):
        return registry.opened(request.state.user["id"])

    @router.post("/api/workspaces/{workspace_id}/open")
    def mark_open(workspace_id: str, request: Request):
        return registry.mark_open(workspace_id, request.state.user["id"])

    @router.post("/api/workspaces", status_code=201)
    async def new_workspace(body: WorkspaceInput, request: Request):
        parent = await asyncio.to_thread(select_workspace_directory, "选择新工作空间的保存位置")
        if parent is None:
            return JSONResponse({"cancelled": True})
        workspace = await asyncio.to_thread(registry.create, parent, body.name, request.state.user["id"])
        start_watcher(workspace)
        return workspace.info()

    @router.post("/api/workspaces/choose")
    async def choose_workspace(request: Request):
        path = await asyncio.to_thread(select_workspace_directory, "选择已有工作空间目录")
        if path is None:
            return {"cancelled": True}
        workspace = await asyncio.to_thread(registry.add, path, user_id=request.state.user["id"])
        start_watcher(workspace)
        return workspace.info()

    @router.get("/api/workspaces/{workspace_id}/assistant")
    def assistant(workspace_id: str):
        return read_state(registry.get(workspace_id))

    @router.put("/api/workspaces/{workspace_id}/assistant")
    def save_assistant(workspace_id: str, body: AssistantInput):
        workspace = registry.get(workspace_id)
        return save_state(workspace, body)

    @router.get("/api/workspaces/{workspace_id}/assistant/sources/{message_id}/{index}")
    def source(workspace_id: str, message_id: str, index: int):
        return locate_source(registry.get(workspace_id), message_id, index)

    return router
