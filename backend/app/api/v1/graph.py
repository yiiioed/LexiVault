"""Theme graph API: per-account SQLite workspace, shared vocabulary, read-only PDF.

Ported from the standalone S5 graph module. Identity comes from the host
application's account session (``request.state.user``); the graph data root is
``<data_dir>/graph``.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ...graph.business import check, fold, guard, perform, selection, terms
from ...graph.library import configure, library, page_data, real_state, scan, verified_file
from ...graph.store import clone, dump, now
from ...graph.workspace_graph import build_workspace_graph


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


Name = Annotated[str, Field(min_length=1, max_length=240)]
Id = Annotated[str, Field(min_length=1, max_length=100)]


class Selection(Model):
    text: Annotated[str, Field(min_length=1, max_length=2000)]
    offset: int = Field(ge=0, le=1000000)
    page: int = Field(ge=1, le=10000)
    version: Id
    abstract: bool = False
    context: str = ""


class Check(Model):
    name: Name
    paper: Id | None = None
    selection: Selection | None = None


class Create(Model):
    name: Name
    definition: str = Field(default="", max_length=4000)
    enabled: bool = False


class Edit(Create):
    id: Id


class Ident(Model):
    id: Id


class Exclude(Ident):
    flag: bool


class Annotate(Create):
    paper: Id
    selection: Selection
    target: Id | None = None
    restore: bool = False


class Scenario(Model):
    value: Literal[
        "normal",
        "unconfigured",
        "first",
        "processing",
        "empty",
        "noabstract",
        "partial",
        "offline",
        "lag",
        "index",
        "denied",
    ]


class Configure(Model):
    path: Annotated[str, Field(min_length=1, max_length=1024)]


class Empty(Model):
    pass


class Mutation(Model):
    revision: int = Field(ge=0)
    args: dict


MODELS = {
    "create": Create,
    "edit": Edit,
    "remove": Ident,
    "pin": Ident,
    "exclude": Exclude,
    "annotate": Annotate,
    "scenario": Scenario,
    "configure": Configure,
    "undo": Empty,
    "reset": Empty,
}


def graph_router(runtime):
    router = APIRouter(prefix="/api/graph", tags=["graph"])
    store = runtime.store
    vocab = runtime.vocabulary
    data_root = runtime.data_dir

    def require_user(request: Request) -> dict:
        user = getattr(request.state, "user", None)
        if not user:
            raise HTTPException(401, "请先登录账号")
        return user

    def workspace(request: Request):
        return request.app.state.registry.current(require_user(request)["id"])

    def owner(request: Request) -> str:
        ws = workspace(request)
        if not ws:
            raise HTTPException(409, "请先选择工作空间。")
        store.ensure_workspace(ws["id"], ws["path"])
        return ws["id"]

    def public(request: Request, state: dict, mode: str | None = None) -> dict:
        user = request.state.user
        out = {
            **state,
            "account": user.get("nickname") or user.get("email") or "",
            "mode": mode or ("local_pdf" if "library" in state else "synthetic_fixture"),
            "authority": "sqlite",
        }
        if "library" in state:
            try:
                out["resource_version"] = vocab.info()["version"]
            except (sqlite3.Error, ValueError, KeyError):
                out["resource_version"] = None
        return out

    def empty_state() -> dict:
        return {
            "data": [],
            "links": [],
            "scenario": "unconfigured",
            "path": "",
            "revision": 0,
            "history": [],
            "sync": {"state": "NOT_CONNECTED", "projection_version": None, "pending": 0},
            "resource_version": None,
            "last_success_at": None,
        }

    @router.get("/state")
    def state(request: Request):
        ws = workspace(request)
        if not ws:
            out = public(request, empty_state())
            out["workspace"] = None
            return out
        workspace_id = ws["id"]
        try:
            store.ensure_workspace(workspace_id, ws["path"])
            build_workspace_graph(store, vocab, workspace_id, ws["path"])
        except HTTPException:
            raise
        except Exception as error:
            print("Workspace graph build failed:", type(error).__name__, str(error)[:200], flush=True)
            raise HTTPException(500, "图谱构建失败，请稍后重试。") from error
        with store.transaction(workspace_id) as db:
            out = public(request, store.load(db), mode="workspace_pdf")
        out["workspace"] = ws
        return out

    # Shared, read-only vocabulary resource; demo vocab remains isolated.
    @router.get("/vocabulary/info")
    def vocabulary_info(request: Request):
        require_user(request)
        try:
            return vocab.info()
        except (sqlite3.Error, ValueError) as error:
            raise HTTPException(503, "科研词表资源不可用") from error

    @router.get("/vocabulary/search")
    def vocabulary_search(
        request: Request,
        q: str = Query("", max_length=240),
        source: Literal["", "openalex", "unesco", "mesh", "chebi"] = "",
        mode: Literal["prefix", "exact", "external", "contains"] = "prefix",
        offset: int = Query(0, ge=0, le=100000),
        limit: int = Query(50, ge=1, le=100),
    ):
        require_user(request)
        try:
            return vocab.search(q, source, mode, offset, limit)
        except (sqlite3.Error, ValueError) as error:
            raise HTTPException(503, "科研词表资源不可用") from error

    @router.get("/vocabulary/concepts/{kid}")
    def vocabulary_concept(kid: str, request: Request):
        require_user(request)
        try:
            result = vocab.get(kid)
        except (sqlite3.Error, ValueError) as error:
            raise HTTPException(503, "科研词表资源不可用") from error
        if result is None:
            raise HTTPException(404, "概念不存在")
        return result

    @router.post("/check")
    def candidate(body: Check, request: Request):
        account = owner(request)
        try:
            with store.transaction(account) as db:
                if library(db)["mode"] == "local_pdf":
                    raise ValueError("真实文献模式的正式词表校验将在 S6/S8 接入")
                s = store.load(db)
                ctx = None
                if body.selection:
                    if not body.paper:
                        raise ValueError("必须指定论文")
                    ctx = selection(s, body.paper, body.selection.model_dump())
                return check(s, body.name, context=ctx)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error

    @router.post("/actions/{action}")
    def mutate(action: str, body: Mutation, request: Request):
        account = owner(request)
        if action not in MODELS:
            raise HTTPException(404, "未知操作")
        try:
            args = MODELS[action].model_validate(body.args).model_dump()
        except ValidationError as error:
            raise HTTPException(422, "操作参数不合法") from error
        try:
            with store.transaction(account, True) as db:
                if library(db)["mode"] == "local_pdf":
                    raise ValueError("真实文献模式暂不开放演示写入；正式主题维护将在 S6–S8 接入")
                s = store.load(db)
                if body.revision != s["revision"]:
                    raise HTTPException(409, "数据已更新，请刷新后重试")
                before = {key: clone(s[key]) for key in ("data", "links", "path", "scenario")}
                label = None
                if action == "undo":
                    guard(s)
                    row = db.execute(
                        "SELECT * FROM operation_history ORDER BY id DESC LIMIT 1"
                    ).fetchone()
                    if not row:
                        raise ValueError("没有可撤销操作")
                    old = json.loads(row["before_state"])
                    current_system = {n["id"] for n in terms(s) if n["origin"] == "system"}
                    if current_system != {n["id"] for n in old["data"] if n.get("origin") == "system"}:
                        raise ValueError("系统资源版本变化，不能撤销")
                    for n in old["data"]:
                        if (
                            n.get("origin") == "personal"
                            and not n.get("deleted")
                            and any(
                                t["id"] != n["id"] and fold(t["name"]) == fold(n["name"])
                                for t in terms(s)
                            )
                        ):
                            raise ValueError("恢复存在名称冲突")
                    s.update(data=old["data"], links=old["links"])
                    result = row["label"]
                    db.execute("DELETE FROM operation_history WHERE id=?", (row["id"],))
                else:
                    result, label = perform(s, action, args)
                    if action == "reset":
                        db.execute("DELETE FROM operation_history")
                    if label:
                        db.execute(
                            "INSERT INTO operation_history(label,before_state,created_at) VALUES(?,?,?)",
                            (label, dump(before), now()),
                        )
                store.save(db, s)
                revision = body.revision + 1
                db.execute("UPDATE library_source SET revision=? WHERE id=1", (revision,))
                if action == "reset" or action == "scenario" and args["value"] in ("normal", "empty"):
                    db.execute("UPDATE library_source SET last_success_at=? WHERE id=1", (now(),))
                store.enqueue(db, revision, action)
                return {"result": result, "state": public(request, store.load(db))}
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        except sqlite3.Error as error:
            raise HTTPException(500, "SQLite 写入失败，事务已回滚") from error

    @router.post("/library/configure")
    def configure_library(body: Configure, request: Request):
        account = owner(request)
        try:
            with runtime.lock_for(account):
                with store.transaction(account, True) as db:
                    configure(db, body.path, data_root)
                with store.transaction(account, True) as db:
                    report = scan(db, store)
                    return {
                        "report": report,
                        "state": public(request, real_state(db, store.load(db))),
                    }
        except (ValueError, OSError) as error:
            raise HTTPException(422, str(error)) from error
        except sqlite3.Error as error:
            raise HTTPException(500, "SQLite 写入失败，保留上次快照") from error

    @router.post("/library/scan")
    def scan_library(request: Request):
        account = owner(request)
        try:
            with runtime.lock_for(account), store.transaction(account, True) as db:
                report = scan(db, store)
                return {
                    "report": report,
                    "state": public(request, real_state(db, store.load(db))),
                }
        except (ValueError, OSError) as error:
            raise HTTPException(422, str(error)) from error
        except sqlite3.Error as error:
            raise HTTPException(500, "SQLite 写入失败，保留上次快照") from error

    def local_bytes(account: str, pid: str, version: str):
        try:
            with store.transaction(account) as db:
                return verified_file(db, pid, version)
        except (ValueError, OSError) as error:
            raise HTTPException(409, str(error)) from error

    @router.get("/library/papers/{pid}/pdf")
    def original(pid: str, version: str, request: Request):
        return Response(
            local_bytes(owner(request), pid, version),
            media_type="application/pdf",
            headers={"Content-Disposition": 'inline; filename="paper.pdf"'},
        )

    @router.get("/library/papers/{pid}/page/{page}")
    def text_page(pid: str, page: int, version: str, request: Request):
        try:
            return {
                "page": page,
                "version": version,
                "text": page_data(local_bytes(owner(request), pid, version), page),
            }
        except ValueError as error:
            raise HTTPException(422, str(error)) from error

    @router.get("/library/papers/{pid}/image/{page}")
    def image_page(pid: str, page: int, version: str, request: Request):
        try:
            return Response(
                page_data(local_bytes(owner(request), pid, version), page, True),
                media_type="image/png",
            )
        except ValueError as error:
            raise HTTPException(422, str(error)) from error

    return router
