import json
import time

from ..core.exceptions import StoreError
from ..db.database import begin_write
from ..repositories import assistant_repository as repo
from ..storage.vault import relative_path


def read_state(workspace):
    with workspace.db() as db:
        saved = repo.state(db)
        state = json.loads(saved["state_json"]) if saved else {}
        models = state.pop("replyModels", {})
        if not isinstance(models, dict):
            models = {}
        conversations = []
        for row in repo.conversations(db):
            messages = []
            for message in repo.messages(db, row["id"]):
                messages.append(
                    dict(
                        id=message["id"],
                        role=message["role"],
                        text=message["text"],
                        service=bool(message["service"]),
                        citations=json.loads(message["citations_json"]),
                        **({"model": models[message["id"]]} if message["id"] in models else {}),
                    )
                )
            conversations.append(
                dict(
                    id=row["id"],
                    title=row["title"],
                    liked=bool(row["liked"]),
                    demo=False,
                    messages=messages,
                )
            )
        state.update(version=1, workspaceName=workspace.name, conversations=conversations)
        return {"version": saved["version"] if saved else 0, "state": state}


def save_state(workspace, body):
    state = body.state.copy()
    if len(json.dumps(state, ensure_ascii=False).encode()) > 8 * 1024 * 1024:
        raise StoreError("对话数据过大，请导出备份后整理。", 413)
    conversations = state.pop("conversations", [])
    state.pop("replyModels", None)
    if not isinstance(conversations, list) or len(conversations) > 100:
        raise StoreError("对话格式无效。", 422)
    ids = set()
    message_ids = set()
    projects = state.get("projects", [])
    if not isinstance(projects, list) or len(projects) > 100:
        raise StoreError("项目列表无效。", 422)
    project_ids = set()
    for p in projects:
        if (not isinstance(p, dict) or not isinstance(p.get("id"), str) or not 1 <= len(p["id"]) <= 100
                or p["id"] in project_ids or not isinstance(p.get("name"), str) or not 1 <= len(p["name"].strip()) <= 100
                or p.get("kind") not in ("pdf", "markdown", "folder")):
            raise StoreError("项目名称或资料类型无效。", 422)
        p["path"] = relative_path(p.get("path"), root_allowed=p["kind"] == "folder")
        if p["kind"] != "folder" and not p["path"].lower().endswith(".pdf" if p["kind"] == "pdf" else ".md"):
            raise StoreError("项目资料类型与文件不一致。", 422)
        project_ids.add(p["id"])
    links = state.get("chatProjects", {})
    if not isinstance(links, dict) or any(not isinstance(v, str) or v not in project_ids for v in links.values()):
        raise StoreError("对话所属项目无效。", 422)
    sources = state.get("projectSources", {})
    if not isinstance(sources, dict) or any(not isinstance(rows,list) or any(not isinstance(s,dict)
            or not isinstance(s.get("path"),str) or not isinstance(s.get("revision"),str)
            or not isinstance(s.get("page"),int) for s in rows) for rows in sources.values()):
        raise StoreError("项目引用格式无效。", 422)
    for conversation in conversations:
        if (
            not isinstance(conversation, dict)
            or not isinstance(conversation.get("id"), str)
            or not 1 <= len(conversation["id"]) <= 100
            or conversation["id"] in ids
        ):
            raise StoreError("对话标识无效或重复。", 422)
        ids.add(conversation["id"])
        if (
            not isinstance(conversation.get("title"), str)
            or len(conversation["title"]) > 120
            or not isinstance(conversation.get("messages"), list)
            or len(conversation["messages"]) > 150
        ):
            raise StoreError("对话格式无效。", 422)
        for message in conversation["messages"]:
            if (
                not isinstance(message, dict)
                or not isinstance(message.get("id"), str)
                or not 1 <= len(message["id"]) <= 100
                or message["id"] in message_ids
                or message.get("role") not in {"user", "assistant"}
                or not isinstance(message.get("text"), str)
                or len(message["text"]) > 50000
            ):
                raise StoreError("消息格式无效。", 422)
            message_ids.add(message["id"])
            if "model" in message:
                label = message["model"]
                if message["role"] != "assistant" or not isinstance(label, str) or len(label) > 256:
                    raise StoreError("回答的模型名称无效。", 422)
                state.setdefault("replyModels", {})[message["id"]] = label
            if not isinstance(message.get("citations", []), list) or any(
                not isinstance(v, str) or len(v) > 100 for v in message.get("citations", [])
            ):
                raise StoreError("引用格式无效。", 422)
    if "chatProjects" in state:
        state["chatProjects"] = {k:v for k,v in links.items() if k in ids}
    if "projectSources" in state:
        state["projectSources"] = {k:v for k,v in sources.items() if k in message_ids}
    with workspace.db() as db:
        begin_write(db)
        old = repo.version(db)
        version = old[0] if old else 0
        if version != body.expected_version:
            raise StoreError("其他页面已更新对话，当前草稿已保留。请刷新后重试。", 409)
        repo.clear_conversations(db)
        now = time.time()
        for index, c in enumerate(conversations):
            repo.insert_conversation(
                db, (c["id"], c["title"], int(bool(c.get("liked"))), index, now, now)
            )
            for position, m in enumerate(c["messages"]):
                repo.insert_message(
                    db,
                    (
                        m["id"],
                        c["id"],
                        m["role"],
                        m["text"],
                        int(bool(m.get("service"))),
                        json.dumps(m.get("citations", [])),
                        position,
                    ),
                )
        repo.save_state(db, (version + 1, json.dumps(state, ensure_ascii=False)))
    return {"version": version + 1}
