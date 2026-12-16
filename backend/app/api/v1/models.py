import asyncio
import json

from fastapi import APIRouter, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import StreamingResponse
from fastapi.routing import APIRoute

from ...core.exceptions import StoreError
from ...integrations import model_api
from ...schemas.models import ChatInput, Connection, ProviderInput, Selection
from ...services.model_service import ModelService
from ...services import project_materials


class PrivateRoute(APIRoute):
    """Do not echo submitted keys or conversation text in validation errors."""

    def get_route_handler(self):
        handle = super().get_route_handler()

        async def private(request):
            try:
                return await handle(request)
            except RequestValidationError as error:
                raise StoreError("请检查厂商名称、模型 ID 和输入长度。", 422) from error

        return private


def models_router(accounts, registry):
    router = APIRouter(prefix="/api/models", tags=["models"], route_class=PrivateRoute)
    service = ModelService(accounts.path)

    @router.get("")
    def catalog(request: Request):
        return service.catalog(request.state.user["id"])

    @router.post("/providers")
    def save(body: ProviderInput, request: Request):
        return service.save(request.state.user["id"], body)

    @router.delete("/providers/{provider_id}")
    def delete(provider_id: str, version: int, request: Request):
        return service.delete(request.state.user["id"], provider_id, version)

    @router.put("/selection")
    def select(body: Selection, request: Request):
        return service.select(request.state.user["id"], body.id)

    @router.post("/discover")
    async def discover(body: Connection, request: Request):
        key = await asyncio.to_thread(service.credentials, request.state.user["id"], body)
        return {"models": await model_api.list_models(body.base_url, key)}

    @router.post("/chat")
    async def chat(body: ChatInput, request: Request):
        target = await asyncio.to_thread(service.chat_target, request.state.user["id"], body.id)
        if body.messages[-1].role != "user":
            raise StoreError("请填写研究问题。", 422)

        async def events():
            try:
                async with asyncio.timeout(300):
                    async for text in model_api.chat(*target, body.messages):
                        yield json.dumps({"text": text}, ensure_ascii=False) + "\n"
                yield '{"done":true}\n'
            except StoreError as error:
                yield json.dumps({"error": error.message}, ensure_ascii=False) + "\n"
            except TimeoutError:
                yield '{"error":"回答时间过长，已停止生成。"}\n'

        return StreamingResponse(events(), media_type="application/x-ndjson",
                                 headers={"X-Accel-Buffering": "no"})

    @router.post("/project-chat/{workspace_id}/{conversation_id}")
    async def project_chat(workspace_id: str, conversation_id: str, body: ChatInput, request: Request):
        owner = request.state.user["id"]
        workspace = await asyncio.to_thread(registry.authorized, workspace_id, owner)
        base_url, model, key = await asyncio.to_thread(service.chat_target, owner, body.id)
        if body.messages[-1].role != "user":
            raise StoreError("请填写研究问题。", 422)
        native = base_url.rstrip("/") in {"https://api.deepseek.com", "https://api.deepseek.com/v1"} and model == "deepseek-flash"
        sources, evidence, uploads, warnings = await asyncio.to_thread(
            project_materials.prepare, workspace, conversation_id, body.messages[-1].text, native)

        async def events():
            try:
                async with asyncio.timeout(300):
                    file_ids = [await model_api.upload_pdf("https://api.deepseek.com", key, owner, name, data)
                                for name, data in uploads]
                    yield json.dumps({"sources": sources, "warnings": warnings[:5]}, ensure_ascii=False) + "\n"
                    async for text in model_api.chat(base_url, model, key, body.messages, evidence=evidence, file_ids=file_ids):
                        yield json.dumps({"text": text}, ensure_ascii=False) + "\n"
                    yield '{"done":true}\n'
            except StoreError as error:
                yield json.dumps({"error": error.message}, ensure_ascii=False) + "\n"
            except TimeoutError:
                yield '{"error":"项目资料处理或模型回答超时。"}\n'

        return StreamingResponse(events(), media_type="application/x-ndjson", headers={"X-Accel-Buffering": "no"})

    return router
