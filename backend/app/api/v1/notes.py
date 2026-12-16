import asyncio

from fastapi import APIRouter

from ...schemas.documents import NoteInput


def notes_router(registry, notify):
    router = APIRouter()

    @router.get("/api/workspaces/{workspace_id}/documents/{doc_id}/note")
    def read_note(workspace_id: str, doc_id: str):
        return registry.get(workspace_id).note(doc_id)

    @router.put("/api/workspaces/{workspace_id}/documents/{doc_id}/note")
    async def save_note(workspace_id: str, doc_id: str, body: NoteInput):
        result = await asyncio.to_thread(
            registry.get(workspace_id).save_note,
            doc_id,
            body.markdown,
            body.expected_revision,
            body.path,
        )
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

    return router
