"""Local assets are authoritative; SQLite tracks identities and reading state."""

from __future__ import annotations

import json
import tempfile
import time
import uuid
from pathlib import Path

from ..common.constants import MAX_PDF
from ..core.config import PACKAGE_NAME, PROJECT_DIR
from ..core.exceptions import StoreError
from ..repositories import document_repository as repo
from ..storage.local_files import atomic_write, digest, within
from ..utils.inspect_pdf import validate_pdf


class DocumentService:
    def sync_papers(self):
        import subprocess
        import sys

        from ..storage.vault import visible_paths

        seen = getattr(self, "_pdf_seen", {})
        errors = getattr(self, "_pdf_errors", {})
        indexed = {
            k: v for k, v in getattr(self, "_paper_paths", {}).items() if within(self.root, k).is_file()
        }
        with self.lock:
            with self.db() as db:
                rows = [dict(r) for r in repo.attachments(db)]
            bypath = {r["rel_path"]: r for r in rows}
            byhash = {r["sha256"]: r for r in rows}
            for path in visible_paths(self.root):
                if not path.is_file() or path.suffix.lower() != ".pdf":
                    continue
                rel = path.relative_to(self.root).as_posix()
                try:
                    stat = path.stat()
                    signature = (stat.st_mtime_ns, stat.st_size)
                    if rel in bypath:
                        indexed[rel] = bypath[rel]["document_id"]
                    if seen.get(rel) == signature:
                        continue
                    seen[rel] = signature
                    errors.pop(rel, None)
                    if stat.st_size > MAX_PDF:
                        raise StoreError("PDF 超过 50 MiB。")
                    data = path.read_bytes()
                    sha = digest(data)
                    if rel in bypath:
                        continue
                    previous = byhash.get(sha)
                    if previous:
                        indexed[rel] = previous["document_id"]
                        if (
                            previous["rel_path"].startswith(".lexivault/trash/")
                            or not within(self.root, previous["rel_path"]).exists()
                        ):
                            with self.db() as db:
                                repo.move_attachment(db, (rel, path.name, previous["id"]))
                        continue
                    report = subprocess.run(
                        [sys.executable, "-m", f"{PACKAGE_NAME}.app.utils.inspect_pdf", str(path)],
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        timeout=30,
                        cwd=str(PROJECT_DIR),
                    )
                    result = json.loads(report.stdout)
                    if result.get("error"):
                        raise StoreError(result["error"])
                    item = self.ingest(data, path.name, result["pages"], existing_path=rel)
                    indexed[rel] = item["id"]
                    with self.db() as db:
                        row = repo.attachment_by_hash(db, sha)
                    if row:
                        byhash[sha] = dict(row)
                except (OSError, ValueError, StoreError, subprocess.TimeoutExpired) as error:
                    errors[rel] = str(error)
            self._pdf_seen = seen
            self._paper_paths = indexed
            self._pdf_errors = errors
            self._paper_warnings = [
                {"path": p, "message": m} for p, m in errors.items() if within(self.root, p).is_file()
            ]

    def documents(self):
        from ..storage.recycle import active_deleted_paths, is_recycled

        self.sync_papers()
        deleted = active_deleted_paths(self)
        with self.db() as db:
            return [
                self.public(dict(row))
                for row in repo.list_documents(db)
                if not (row["rel_path"] or "").startswith(".lexivault/trash/")
                and not is_recycled(row["rel_path"] or "", deleted)
            ]

    def document(self, doc_id):
        with self.db() as db:
            row = repo.document_by_id(db, doc_id)
        if row is None:
            raise StoreError("当前工作空间中没有这篇文献。", 404)
        return dict(row)

    def public(self, row):
        exists = bool(row["rel_path"] and within(self.root, row["rel_path"]).is_file())
        result = {
            key: row[key]
            for key in (
                "id",
                "title",
                "filename",
                "sha256",
                "page_count",
                "last_page",
                "source",
                "source_url",
                "year",
                "abstract",
                "doi",
                "document_type",
                "reading_status",
                "revision_id",
                "parse_status",
                "metadata_version",
                "rel_path",
            )
        }
        return result | {
            "file_available": exists,
            "authors": json.loads(row["authors_json"]),
            "fulltext_status": "available"
            if exists
            else ("missing" if row["rel_path"] else "metadata_only"),
        }

    def _create_document(self, db, title, metadata=None):
        metadata = metadata or {}
        doc_id, now = uuid.uuid4().hex, time.time()
        repo.insert_document(
            db,
            (
                doc_id,
                title,
                json.dumps(metadata.get("authors", []), ensure_ascii=False),
                metadata.get("year"),
                metadata.get("abstract", ""),
                metadata.get("doi"),
                metadata.get("document_type", "paper"),
                now,
                now,
            ),
        )
        return doc_id

    def ingest(
        self,
        data: bytes,
        filename: str,
        page_count: int,
        source="local",
        source_url="",
        document_id=None,
        directory="",
        existing_path=None,
        metadata=None,
        source_record=None,
    ):
        """Store and index validated local uploads or downloads."""
        if not data.startswith(b"%PDF-") or len(data) > MAX_PDF:
            raise StoreError("仅支持不超过 50 MiB 的 PDF 文件。")
        sha = digest(data)
        with self.lock, self.db() as db:
            if document_id:
                self.document(document_id)
            existing = repo.attachment_by_hash(db, sha)
            if existing:
                if document_id and existing["document_id"] != document_id:
                    raise StoreError("这份原件已属于另一篇文献，请确认是否为重复条目。", 409)
                original = within(self.root, existing["rel_path"])
                restored = not original.exists() or existing["rel_path"].startswith(".lexivault/trash/")
                if restored:
                    from ..storage.vault import unique_path

                    original = unique_path(self.root, directory, Path(filename.replace("\\", "/")).name)
                    atomic_write(original, data)
                    repo.move_attachment(
                        db, (original.relative_to(self.root).as_posix(), original.name, existing["id"])
                    )
                if source_record:
                    self._source(db, existing["document_id"], source_record)
                db.commit()
                return self.public(self.document(existing["document_id"])) | {
                    "duplicate": True,
                    "restored": restored,
                }
            filename = Path(filename.replace("\\", "/")).name[:240] or "paper.pdf"
            metadata = metadata or {}
            doc_id = document_id or self._create_document(
                db, metadata.get("title", Path(filename).stem), metadata
            )
            attachment, revision, now = uuid.uuid4().hex, uuid.uuid4().hex, time.time()
            from ..storage.vault import unique_path, user_path

            target = (
                user_path(self.root, existing_path)
                if existing_path
                else unique_path(self.root, directory, filename)
            )
            rel = target.relative_to(self.root).as_posix()
            if not existing_path:
                atomic_write(target, data)
            repo.insert_attachment(
                db, (attachment, doc_id, filename, rel, "application/pdf", len(data), sha, now)
            )
            repo.insert_revision(db, (revision, attachment, sha, page_count, now))
            repo.activate_revision(db, (revision, attachment))
            repo.set_primary(db, (attachment, now, doc_id))
            repo.initialize_progress(db, (doc_id, revision, now))
            self._source(db, doc_id, source_record or {"provider": source, "url": source_url})
        return self.public(self.document(doc_id)) | {"duplicate": False}

    def original(self, doc_id, revision=None):
        self.sync_papers()
        row = self.document(doc_id)
        if (row["rel_path"] or "").startswith(".lexivault/trash/"):
            raise StoreError("论文已移入回收站，请先恢复。", 404)
        if not row["rel_path"]:
            raise StoreError("这篇文献仅收藏了元数据，尚未补充 PDF 全文。", 404)
        path = within(self.root, row["rel_path"])
        if not path.is_file():
            raise StoreError("PDF 原件已被移动或删除，请恢复原文件。", 404)
        if path.stat().st_size > MAX_PDF:
            raise StoreError("PDF 原件超过文件大小限制。", 409)
        actual = digest(path.read_bytes())
        if actual != row["sha256"] or (revision and revision not in {row["sha256"], row["revision_id"]}):
            raise StoreError("PDF 版本已改变。请单独导入新版本，避免已有页码引用指向错误内容。", 409)
        return path, row

    def set_position(self, doc_id, page):
        row = self.document(doc_id)
        if page < 1 or page > row["page_count"]:
            raise StoreError("页码超出论文范围。")
        with self.db() as db:
            repo.set_position(db, (doc_id, row["revision_id"], page, time.time()))
            repo.mark_reading(db, doc_id)


def import_pdf(workspace, temp_root, data, filename, document_id, directory):
    if len(data) > MAX_PDF or not data.startswith(b"%PDF-"):
        raise StoreError("请选择不超过 50 MiB 的 PDF 原件。", 413 if len(data) > MAX_PDF else 400)

    with tempfile.TemporaryDirectory(prefix="import-", dir=temp_root) as temp:
        path = Path(temp) / "input.pdf"
        path.write_bytes(data)
        count = validate_pdf(path)
    return workspace.ingest(
        data, filename or "paper.pdf", count, document_id=document_id, directory=directory
    )
