"""Markdown is authoritative. SQLite indexes plans; rich editor JSON is a hash-bound cache."""

import re
from collections import Counter
from datetime import datetime, timezone

from markdown_it import MarkdownIt

from ..core.exceptions import StoreError

MAX_TEXT = 8 * 1024 * 1024
ID = re.compile(r"^[\w-]{1,160}$", re.ASCII)
HEADER = re.compile(r"\A\ufeff?---\r?\n([\s\S]{0,16384}?)\r?\n---(?:\r?\n|$)")


def paper_links(markdown):
    return Counter(
        token.attrGet("href")
        for block in MarkdownIt("commonmark").parse(markdown)
        for token in block.children or []
        if token.type == "link_open" and (token.attrGet("href") or "").startswith("paper://")
    )


def now():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def validate_id(value):
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise StoreError("计划或附件标识无效。", 422)
    return value


def read_bytes(path, limit=MAX_TEXT):
    if path.stat().st_size > limit:
        raise StoreError("计划文件过大，请在外部编辑器整理后重试。", 413)
    with path.open("rb") as handle:
        data = handle.read(limit + 1)
    if len(data) > limit:
        raise StoreError("计划文件过大，请在外部编辑器整理后重试。", 413)
    return data


def split_markdown(data):
    try:
        text = data.decode("utf-8-sig")
    except UnicodeError:
        raise StoreError("计划文件不是 UTF-8 编码，原文件已保留。", 422)
    match = HEADER.match(text)
    marker = None
    if match:
        markers = re.findall(r"^lexivault_plan:\s*(.*?)\s*$", match.group(1), re.M)
        if len(markers) > 1:
            raise StoreError("身份字段重复，请先整理本地文件。", 422)
        if markers:
            marker = validate_id(markers[0].strip("\"'"))
    body = text[match.end() :] if match else text
    title = re.match(r"\A\s*# ([^\r\n]+)\r?\n", body)
    return (
        marker,
        title.group(1).strip()[:160] if title else None,
        body[title.end() :].lstrip("\r\n") if title else body,
    )
