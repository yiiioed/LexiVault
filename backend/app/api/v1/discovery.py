"""Search literature providers and acquire selected papers into a local workspace."""

import asyncio
import json
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request

from ...core.exceptions import StoreError
from ...integrations.arxiv import Arxiv
from ...integrations.openalex import OpenAlex, require_key
from ...integrations.public_literature import Crossref, EuropePMC
from ...schemas.discovery import Acquisition, Provider
from ...services.credential_service import CredentialVault
from ...services.discovery_service import acquire, search_papers


async def credential_body(request):
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 4096:
            raise StoreError("OpenAlex Key 请求格式有误。", 422)
        body.extend(chunk)
    try:
        payload = json.loads(body)
    except (ValueError, UnicodeError) as error:
        raise StoreError("OpenAlex Key 请求格式有误。", 422) from error
    if not isinstance(payload, dict) or not isinstance(payload.get("key"), str):
        raise StoreError("请输入 OpenAlex API Key。", 422)
    return require_key(payload["key"].strip())


def discovery_router(registry, notify, accounts):
    router = APIRouter(tags=["discovery"])
    arxiv, openalex = Arxiv(), OpenAlex()
    public_sources = {"crossref": Crossref(), "europepmc": EuropePMC()}
    credentials = CredentialVault(accounts.path)

    @router.get("/api/discovery/openalex/credential")
    def openalex_status(request: Request):
        return {"configured": credentials.configured(request.state.user["id"])}

    @router.put("/api/discovery/openalex/credential")
    async def bind_openalex(request: Request):
        key = await credential_body(request)
        user_id = request.state.user["id"]
        await asyncio.to_thread(openalex.check_key, key)
        await asyncio.to_thread(credentials.save_openalex, user_id, key)
        return {"configured": True}

    @router.delete("/api/discovery/openalex/credential")
    def unbind_openalex(request: Request):
        credentials.remove_openalex(request.state.user["id"])
        return {"configured": False}

    @router.get("/api/discovery/{provider}/search")
    def search(
        provider: Provider,
        request: Request,
        query: Annotated[str, Query(min_length=1, max_length=300)],
        year_from: Annotated[int, Query(ge=1900, le=2100)] = 1900,
        year_to: Annotated[int, Query(ge=1900, le=2100)] = 2100,
        sort: Literal["relevance", "newest", "oldest"] = "relevance",
        start: Annotated[int, Query(ge=0, lt=1000)] = 0,
        limit: Annotated[int, Query(ge=1, le=50)] = 10,
    ):
        return search_papers(
            provider,
            query,
            year_from,
            year_to,
            sort,
            start,
            limit,
            arxiv,
            openalex,
            credentials,
            request.state.user["id"],
            public_sources,
        )

    @router.post("/api/workspaces/{workspace_id}/discovery/{provider}/acquire")
    async def acquire_paper(workspace_id: str, provider: Provider, body: Acquisition, request: Request):
        source, key = public_sources.get(provider, arxiv), None
        if provider == "openalex":
            source = openalex
            key = require_key(
                await asyncio.to_thread(credentials.openalex_key, request.state.user["id"])
            )
        result = await asyncio.to_thread(
            acquire, registry.get(workspace_id), source, body, provider, key
        )
        if result["status"] in {"downloaded", "metadata_only"}:
            await notify(workspace_id)
        return result

    return router
