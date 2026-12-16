"""Local assets are authoritative; SQLite tracks identities and reading state."""

from __future__ import annotations

import re
import time
import uuid
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from markdown_it import MarkdownIt

from ..common.constants import MAX_NOTE, NOTE_HEADER
from ..core.exceptions import StoreError
from ..repositories import note_repository as repo
from ..storage import history as snapshots
from ..storage.local_files import atomic_write, digest, within


class NoteService:
    def note(self, doc_id):
        from ..services.plan_service import PlanStore
        from ..storage.markdown import HEADER

        row = self.document(doc_id)
        if not row["note_id"]:
            filename = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", row["title"])[:100] + "阅读笔记.md"
            parent = Path(row["rel_path"]).parent.as_posix() if row["rel_path"] else ""
            if parent == ".":
                parent = ""
            return {
                "markdown": "",
                "revision": "uncreated",
                "missing": False,
                "path": "",
                "id": None,
                "suggested_path": "/".join(filter(None, [parent, filename])),
            }
        plans = PlanStore(self)
        plans.scan()
        if row["note_id"] in plans.errors:
            raise StoreError(plans.errors[row["note_id"]], 409)
        row = self.document(doc_id)
        path = within(self.root, row["note_path"])
        if not path.is_file() or row["note_path"].startswith(".lexivault/trash/"):
            self._sync_note(row["note_id"], "missing", "", missing=True)
            return {
                "markdown": "",
                "revision": "missing",
                "missing": True,
                "path": str(path),
                "id": row["note_id"],
            }
        if path.stat().st_size > MAX_NOTE:
            raise StoreError("笔记超过 2 MiB。", 413)
        raw = path.read_bytes()
        try:
            text = raw.decode("utf-8-sig").replace("\r\n", "\n")
        except UnicodeError:
            raise StoreError("笔记必须是 UTF-8 编码。", 409)
        header = HEADER.match(text)
        markdown = text[header.end() :] if header else text
        self._sync_note(row["note_id"], digest(raw), markdown)
        return {
            "markdown": markdown,
            "revision": digest(raw),
            "missing": False,
            "path": str(path),
            "id": row["note_id"],
        }

    def _sync_note(self, note_id, content_hash, markdown, missing=False):
        with self.lock, self.db() as db:
            current = repo.note_state(db, note_id)
            if (
                current
                and current["content_hash"] == content_hash
                and bool(current["missing"]) == missing
            ):
                return
            repo.sync_note(db, (content_hash, int(missing), time.time(), note_id))
            if missing:
                return
            repo.clear_citations(db, note_id)
            for block in MarkdownIt("commonmark").parse(markdown):
                for token in block.children or []:
                    if token.type != "link_open":
                        continue
                    raw = token.attrGet("href") or ""
                    if not raw.startswith("paper://"):
                        continue
                    url = urlparse(raw)
                    query = parse_qs(url.query)
                    version = query.get("revision", [""])[0]
                    page_text = query.get("page", [""])[0]
                    page = int(page_text) if page_text.isdigit() and len(page_text) <= 8 else None
                    target = repo.find_revision(db, (url.netloc, version, version))
                    valid = bool(target and page and page <= target["page_count"])
                    repo.insert_citation(
                        db,
                        (
                            uuid.uuid4().hex,
                            note_id,
                            url.netloc,
                            target["id"] if target else None,
                            page,
                            raw,
                            "valid" if valid else "unresolved",
                        ),
                    )

    def save_note(self, doc_id, markdown, expected, path=None):
        from ..services.plan_service import PlanStore
        from ..storage.markdown import HEADER
        from ..storage.vault import user_path

        if len(markdown.encode()) > MAX_NOTE - 512:
            raise StoreError("笔记超过 2 MiB，未保存。", 413)
        with self.lock:
            current = self.note(doc_id)
            if current["revision"] != expected:
                raise StoreError("笔记已被其他编辑器修改，当前草稿仍保留。", 409, current=current)
            if current["missing"]:
                raise StoreError("本地笔记已删除，请恢复文件或保存副本。", 409)
            if expected == "uncreated":
                chosen = path or current["suggested_path"]
                target = user_path(self.root, chosen)
                if target.suffix.lower() != ".md":
                    raise StoreError("阅读笔记必须是 Markdown 文件。", 422)
                if not target.parent.is_dir():
                    raise StoreError("请先创建目标文件夹。", 404)
                if target.exists():
                    raise StoreError("此位置已有文件，请关联已有笔记或换一个名称。", 409)
                identity = uuid.uuid4().hex
                prefix = f"---\nlexivault_plan: {identity}\nlexivault_document: {doc_id}\n---\n"
                data = (prefix + markdown).encode()
                atomic_write(target, data)
                try:
                    with self.db() as db:
                        repo.insert_note(
                            db,
                            (
                                identity,
                                doc_id,
                                target.relative_to(self.root).as_posix(),
                                "",
                                time.time(),
                                time.time(),
                            ),
                        )
                except Exception:
                    if target.exists() and digest(target.read_bytes()) == digest(data):
                        target.unlink()
                    raise
            else:
                target = Path(current["path"])
                old = target.read_bytes()
                text = old.decode("utf-8-sig")
                match = HEADER.match(text)
                prefix = match.group(0) if match else NOTE_HEADER.format(id=doc_id)
                new = (prefix + markdown).encode()
                atomic_write(
                    within(self.root, f".lexivault/history/notes/{doc_id}/{digest(old)}.md"), old
                )
                if digest(target.read_bytes()) != expected:
                    raise StoreError("保存前检测到外部修改，草稿保留。", 409)
                atomic_write(target, new)
            PlanStore(self).scan()
            return self.note(doc_id)

    def attach_note(self, doc_id, path):
        from ..services.plan_service import PlanStore
        from ..storage.vault import user_path

        self.document(doc_id)
        candidate = user_path(self.root, path)
        if not candidate.is_file() or candidate.suffix.lower() != ".md":
            raise StoreError("请选择工作空间内的 Markdown。", 422)
        PlanStore(self).scan()
        path = candidate.relative_to(self.root).as_posix()
        with self.lock, self.db() as db:
            plan = repo.plan_by_path(db, candidate.relative_to(self.root).as_posix())
            if not plan:
                raise StoreError("此文件无法识别，请检查编码。", 422)
            existing = repo.document_by_path(db, path)
            if existing and existing["document_id"] != doc_id:
                raise StoreError("此笔记已关联另一篇论文，请选择其他文件。", 409)
            repo.detach_note(db, doc_id)
            repo.insert_note(db, (plan["id"], doc_id, path, "", time.time(), time.time()))
        return self.note(doc_id)

    def save_conflict(self, doc_id, markdown):
        self.document(doc_id)
        if len(markdown.encode("utf-8")) > MAX_NOTE:
            raise StoreError("草稿超过大小限制。", 413)
        from ..storage.vault import unique_path

        row = self.document(doc_id)
        parent = Path(row["rel_path"]).parent.as_posix() if row.get("rel_path") else ""
        if parent == "." or not (self.root / parent).is_dir():
            parent = ""
        target = unique_path(self.root, parent, f"阅读笔记草稿-{time.time_ns()}.md")
        atomic_write(target, markdown.encode("utf-8"))
        return {"path": str(target)}

    def history(self, doc_id):
        self.document(doc_id)
        return snapshots.history(self.root, doc_id)

    def history_note(self, doc_id, revision):
        self.document(doc_id)
        return snapshots.history_note(self.root, doc_id, revision)
