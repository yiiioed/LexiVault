"""Select evidence strictly inside a chat project's bound workspace path."""
import heapq
import io
import re
import unicodedata
from functools import lru_cache

from pypdf import PdfReader

from ..core.exceptions import StoreError
from ..repositories import document_repository
from ..storage.local_files import digest
from ..storage.markdown import HEADER, read_bytes
from ..storage.vault import user_path, visible_paths
from .assistant_service import read_state

FULL_LIMIT = 180_000
CHUNK = 2200


def locate_source(workspace, message_id, index):
    refs = read_state(workspace)["state"].get("projectSources", {}).get(message_id, [])
    if not 0 <= index < len(refs):
        raise StoreError("未找到这条回答的资料记录。", 404)
    source = refs[index]
    path = user_path(workspace.root, source["path"])
    if not path.is_file():
        return {"missing": True}
    if digest(read_bytes(path, 50 * 1024 * 1024)) != source["revision"]:
        return {"changed": True}
    if path.suffix.lower() == ".md":
        return {"document": None}
    for doc in workspace.documents():
        if doc["rel_path"] == source["path"] or doc["sha256"] == source["revision"]:
            return {"document": doc["id"]}
    raise StoreError("原文尚未进入文献阅读目录。", 404)


def normalized(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


@lru_cache(maxsize=512)
def embedded_title(path, modified_ns, size):
    """Use the file's own title when its filename is just a paper identifier."""
    if size > 50 * 1024 * 1024:
        return ""
    try:
        with path.open("rb") as stream:
            if path.suffix.lower() == ".pdf":
                meta = PdfReader(stream).metadata
                title = meta.title if meta else None
                return title.strip()[:500] if isinstance(title, str) else ""
            text = stream.read(32768).decode("utf-8-sig", errors="ignore")
            heading = re.search(r"^#\s+(.+?)\s*$", HEADER.sub("", text, count=1), re.M)
            return heading[1][:500] if heading else ""
    except Exception:
        return ""


def tokens(text):
    words = re.findall(r"[a-z0-9]+|[\u3400-\u9fff]+", text.casefold())
    result = set()
    for word in words:
        if word.isascii():
            if len(word) > 1:
                result.add(word)
        elif len(word) > 1:
            result.update(word[i:i + 2] for i in range(len(word) - 1))
    return result


def resolve_files(question, entries, previous):
    """Return explicitly named files, or None when the whole project should be searched."""
    def match(name, partial=False):
        term = normalized(name)
        if not term:
            return []
        exact = [e for e in entries if any(term == normalized(a) for a in e["aliases"])]
        return exact or ([e for e in entries if any(term in normalized(a) for a in e["aliases"])] if partial else [])

    selected = []
    def include(matches, name):
        if not matches:
            raise StoreError(f"当前项目中找不到《{name}》。请核对文件名或相对路径。", 422)
        if len(matches) > 1:
            paths = "\n".join(e["path"] for e in matches[:20])
            raise StoreError(f"“{name}”对应多个文件，请在问题里写明相对路径：\n{paths}", 422)
        if matches[0] not in selected:
            selected.append(matches[0])

    title_pattern = r"《([^》]+)》|「([^」]+)」|“([^”]+)”"
    for group in re.findall(title_pattern, question):
        name = next(value for value in group if value)
        include(match(name, True), name)
    # Prefer the longest explicit path/title when names overlap.
    remaining = re.sub(title_pattern, " ", question).casefold()
    aliases = sorted({a for e in entries for a in e["aliases"] if a}, key=lambda a: len(normalized(a)), reverse=True)
    for alias in aliases:
        pattern = re.escape(alias.casefold()).replace(r"\ ", r"\s+")
        if alias[0].isascii() and alias[0].isalnum():
            pattern = r"(?<![a-z0-9])" + pattern
        if alias[-1].isascii() and alias[-1].isalnum():
            pattern += r"(?![a-z0-9])"
        if re.search(pattern, remaining):
            include(match(alias), alias)
            remaining = re.sub(pattern, " ", remaining)
    if re.search(r"\.(?:pdf|md)(?![a-z0-9])", remaining):
        raise StoreError("有指定的文件未在项目中找到。请核对文件名或相对路径。", 422)
    # If one side of a named comparison is absent, do not answer about only the other.
    for left, right in re.findall(r"([A-Za-z][\w.-]*?)\s*(?:和|与|、|以及)\s*([A-Za-z][A-Za-z0-9.-]*)", question, re.ASCII):
        left_matches, right_matches = match(left, True), match(right, True)
        if left_matches and not right_matches:
            include([], right)
        if right_matches and not left_matches:
            include([], left)
    # Recognize distinctive abbreviations occurring in longer titles or filenames.
    for word in re.findall(r"[a-z][a-z0-9-]{2,}", remaining):
        if word in {"pdf", "markdown", "what", "the", "and", "compare", "paper", "summarize"}:
            continue
        matches = match(word, True)
        if matches:
            include(matches, word)
    if selected:
        return selected
    if re.search(r"(?:\.pdf|\.md)(?:\b|$)|(?:这篇|那篇|比较|对比).{1,45}(?:这篇论文|这篇文章)", question, re.I):
        raise StoreError("没有匹配到指定文件。请用《论文名称》或工作空间相对路径再试一次。", 422)
    if previous and re.search(r"这[篇两几些份]|上述|刚才|继续|它们|文中|上面|二者|两者|两篇|各自|它的", question):
        matched = [e for e in entries if e["path"] in previous]
        if len(matched) != len(previous):
            raise StoreError("上一轮的部分资料已移走或超出当前项目范围，请重新指定文件。", 422)
        return matched
    return None


def project_state(workspace, conversation_id):
    state = read_state(workspace)["state"]
    project_id = state.get("chatProjects", {}).get(conversation_id)
    project = next((p for p in state.get("projects", []) if p["id"] == project_id), None)
    if not project:
        raise StoreError("这条对话没有绑定项目。请重新打开对话。", 409)
    chat = next(c for c in state["conversations"] if c["id"] == conversation_id)
    return state, project, chat


def folder_listing(question):
    """Identify requests for the folder's contents, separately from topical searches."""
    names = r"(?:名字|名称|标题|清单|列表)"
    kinds = r"(?:文献|论文|文件|资料|笔记)"
    listing = re.search(kinds + r"的?" + names + r"|(?:有哪些|有几[篇份个]|列出|列一下)(?:哪些|全部|所有)?"
                        + kinds + r"|(?:文件夹|目录)(?:里|中|下)?(?:有些?什么|有什么|有哪些)(?:文件|资料)?[？?。]?$", question)
    note_contents = re.search(r"笔记.{0,8}(?:写了|记了|记录了|内容|写的)|(?:概括|总结|概述).{0,5}笔记", question)
    if not listing and not note_contents:
        return None
    papers = bool(re.search(r"论文|文献", question))
    notes = "笔记" in question
    return papers or not notes, notes or not papers, bool(note_contents)


def prepare(workspace, conversation_id, question, native_pdf):
    state, project, chat = project_state(workspace, conversation_id)
    root = workspace.root
    bound = user_path(root, project["path"], root_allowed=project["kind"] == "folder")
    folder = project["kind"] == "folder"
    if not (bound.is_dir() if folder else bound.is_file()):
        raise StoreError("绑定的资料已移动或删除，请在项目设置中重新选择位置。", 404)
    with workspace.db() as db:
        indexed = {r["rel_path"]: dict(r) for r in document_repository.list_documents(db)}
    entries = []
    for path in visible_paths(bound) if folder else [bound]:
        if path.suffix.lower() not in {".pdf", ".md"} or not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        row = indexed.get(rel, {})
        title = row.get("title") or path.stem
        aliases = [rel, path.name, path.stem, title]
        if folder:
            try:
                checked = user_path(root, rel)
                stat = checked.stat()
                title = embedded_title(checked, stat.st_mtime_ns, stat.st_size) or title
                aliases.append(title)
            except (OSError, StoreError):
                continue
        entries.append({"path": rel, "aliases": aliases, "title": title,
                        "document": row.get("id"), "pages": row.get("page_count") or 0})
    if not entries:
        raise StoreError("项目范围中还没有 PDF 或 Markdown 文件。", 422)
    prior = next((state.get("projectSources", {}).get(m["id"]) for m in reversed(chat["messages"])
                  if not m["service"] and state.get("projectSources", {}).get(m["id"])), [])
    selected = resolve_files(question, entries, {s["path"] for s in prior}) if folder else entries
    listing = folder_listing(question) if folder and not selected else None
    terms = tokens(question)
    overview = bool(re.search(r"概述|综述|总结|概括|有哪些|概览|overview|summary", question, re.I))
    sources, blocks, uploads, ranked, warnings = [], [], [], [], []
    size = 0
    order = 0
    if listing:
        papers, notes, note_contents = listing
        selected = [e for e in entries if (papers if e["path"].lower().endswith(".pdf") else notes)]
        if not selected:
            raise StoreError("当前项目目录中没有符合提问类型的文件。", 422)
        pdf_count = sum(e["path"].lower().endswith(".pdf") for e in selected)
        blocks.append(f"本次目录清单包含 {pdf_count} 篇论文和 {len(selected) - pdf_count} 份笔记。")
    for entry in selected or entries:
        rel = entry["path"]
        path = user_path(root, rel)
        try:
            data = read_bytes(path, 50 * 1024 * 1024)
            revision = digest(data)
            ref = dict(path=rel, revision=revision, document=entry["document"])
            if listing:
                label = "论文" if path.suffix.lower() == ".pdf" else "笔记"
                description = f"{label}：{entry['title']}（文件：{rel}）"
                excerpt = entry["title"]
                if label == "笔记" and note_contents:
                    body = HEADER.sub("", data.decode("utf-8-sig"), count=1).strip()
                    excerpt = body[:400]
                    description += "\n笔记正文：\n" + (body or "（空白笔记）")
                size += len(description)
                if size > FULL_LIMIT:
                    raise StoreError("目录清单和笔记正文超过单次发送长度，请指定子目录或笔记名称。", 413)
                sources.append(dict(ref, page=0, excerpt=excerpt))
                blocks.append(f"[{len(sources)}] {description}")
                continue
            if native_pdf and selected and path.suffix.lower() == ".pdf":
                if len(uploads) >= 20 or sum(len(v[1]) for v in uploads) + len(data) > 100 * 1024 * 1024:
                    raise StoreError("所选原件过多或过大，请分次提问。", 413)
                uploads.append((path.name, data))
                sources.append(dict(ref, page=0, pages=entry["pages"], excerpt="", original=True))
                blocks.append(f"[{len(sources)}] {rel}（随附 PDF 原件 {len(uploads)}）")
                continue
            if path.suffix.lower() == ".pdf":
                pdf = PdfReader(io.BytesIO(data))
                if pdf.is_encrypted:
                    raise ValueError("encrypted")
                sections = ((n, page.extract_text() or "") for n, page in enumerate(pdf.pages, 1))
            else:
                sections = [(0, HEADER.sub("", data.decode("utf-8-sig"), count=1))]
            readable = False
            for page, body in sections:
                body = body.strip()
                if not body:
                    continue
                readable = True
                if selected:
                    size += len(body)
                    if size > FULL_LIMIT:
                        raise StoreError("所选正文超过单次发送长度，请减少文件或拆分长文。", 413)
                    sources.append(dict(ref, page=page, excerpt=body[:400]))
                    blocks.append(f"[{len(sources)}] {rel} 第 {page} 页\n{body}" if page else f"[{len(sources)}] {rel}\n{body}")
                    continue
                for offset in range(0, len(body), CHUNK):
                    snippet = body[offset:offset + CHUNK]
                    score = len(terms & tokens(snippet)) + 2 * len(terms & tokens(path.stem))
                    if score or overview:
                        order += 1
                        candidate = (score, -offset, -order, dict(ref, page=page, excerpt=snippet[:400]), snippet)
                        heapq.heappush(ranked, candidate)
                        if len(ranked) > 16:
                            heapq.heappop(ranked)
            if not readable:
                raise ValueError("empty")
        except StoreError as error:
            if selected:
                raise
            warnings.append(f"{rel} 未纳入本轮回答：{error.message}")
        except Exception:
            warning = f"{rel} 无法提取正文，可能是扫描件、加密文件或文件已变化。"
            if selected:
                raise StoreError(warning, 422)
            warnings.append(warning)
    for _, _, _, ref, snippet in sorted(ranked, reverse=True):
        sources.append(ref)
        blocks.append(f"[{len(sources)}] {ref['path']} 页码 {ref['page'] or '不适用'}\n{snippet}")
    if not sources:
        raise StoreError("在项目资料中未找到与问题相关的可读正文。" + " ".join(warnings[:3]), 422)
    return sources, "\n\n".join(blocks), uploads, warnings
