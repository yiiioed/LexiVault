"""Markdown is authoritative. SQLite indexes plans; rich editor JSON is a hash-bound cache."""

from datetime import datetime

from ..core.exceptions import StoreError
from ..storage.markdown import (
    now,
    validate_id,
)


def base_plan(identity, title):
    stamp = now()
    return dict(
        id=identity,
        title=title[:160],
        summary="",
        status="draft",
        startDate="",
        dueDate="",
        folder="我的研究",
        tags=[],
        attachmentIds=[],
        createdAt=stamp,
        updatedAt=stamp,
        deletedAt=None,
        sample=False,
    )


def validate_plan(plan):
    if not isinstance(plan, dict):
        raise StoreError("计划格式无效。", 422)
    validate_id(plan.get("id"))
    for key, limit in [("title", 160), ("summary", 1000), ("folder", 160)]:
        if not isinstance(plan.get(key), str) or len(plan[key]) > limit:
            raise StoreError("计划信息无效。", 422)
    if (
        not plan["title"].strip()
        or "\n" in plan["title"]
        or "\r" in plan["title"]
        or plan.get("status") not in {"draft", "active", "done", "archived"}
    ):
        raise StoreError("计划标题或状态无效。", 422)
    if (
        not isinstance(plan.get("tags"), list)
        or len(plan["tags"]) > 20
        or any(not isinstance(t, str) or len(t) > 30 for t in plan["tags"])
    ):
        raise StoreError("标签无效。", 422)
    for key in ("createdAt", "updatedAt", "startDate", "dueDate", "deletedAt"):
        value = plan.get(key)
        if key in {"startDate", "dueDate"} and value == "":
            continue
        if key == "deletedAt" and value is None:
            continue
        try:
            datetime.fromisoformat(value.replace("Z", "+00:00"))
        except (ValueError, TypeError, AttributeError):
            raise StoreError("计划日期无效。", 422)
    attachments = plan.get("attachmentIds")
    if (
        not isinstance(attachments, list)
        or len(attachments) > 1000
        or any(not isinstance(v, str) for v in attachments)
        or len(set(attachments)) != len(attachments)
    ):
        raise StoreError("计划附件列表无效。", 422)
    for item in attachments:
        validate_id(item)
    count = 0

    def walk(node, depth=0):
        nonlocal count
        count += 1
        if (
            not isinstance(node, dict)
            or depth > 32
            or count > 50000
            or not isinstance(node.get("type"), str)
        ):
            raise StoreError("正文结构过大或无效。", 422)
        if "text" in node and not isinstance(node["text"], str):
            raise StoreError("正文文本无效。", 422)
        children = node.get("content", [])
        if not isinstance(children, list):
            raise StoreError("正文结构无效。", 422)
        for child in children:
            walk(child, depth + 1)

    walk(plan.get("doc"))
    if plan["doc"].get("type") != "doc":
        raise StoreError("正文格式无效。", 422)
