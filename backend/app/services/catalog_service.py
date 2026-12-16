"""Local assets are authoritative; SQLite tracks identities and reading state."""

from __future__ import annotations

import json
import re
import sqlite3
import time
import uuid

from ..core.exceptions import StoreError
from ..repositories import catalog_repository as repo


class CatalogService:
    def create_metadata(self, metadata, source=None):
        metadata = dict(metadata)
        metadata["doi"] = self.normalize_doi(metadata.get("doi"))
        try:
            with self.lock, self.db() as db:
                doc_id = self._create_document(db, metadata.pop("title"), metadata)
                if source:
                    self._source(db, doc_id, source)
        except sqlite3.IntegrityError:
            raise StoreError("该 DOI 已有文献记录，请编辑已有条目或为其补充附件。", 409)
        return self.public(self.document(doc_id))

    @staticmethod
    def normalize_doi(value):
        if not value or not value.strip():
            return None
        value = re.sub(r"^(https?://(?:dx\.)?doi\.org/|doi:\s*)", "", value.strip(), flags=re.I).lower()
        if not re.fullmatch(r"10\.\d{4,9}/\S+", value):
            raise StoreError("DOI 格式不正确。", 422)
        return value

    def update_metadata(self, doc_id, fields, expected_version):
        self.document(doc_id)
        fields = dict(fields)
        allowed = {"title", "authors", "year", "abstract", "doi", "document_type", "reading_status"}
        if not fields.keys() <= allowed:
            raise StoreError("包含不可编辑字段。", 422)
        if "doi" in fields:
            fields["doi"] = self.normalize_doi(fields["doi"])
        if "authors" in fields:
            fields["authors_json"] = json.dumps(fields.pop("authors"), ensure_ascii=False)
        if fields:
            try:
                with self.db() as db:
                    changed = repo.update_metadata(db, fields, time.time(), doc_id, expected_version)
                    if not changed:
                        raise StoreError("文献信息已被其他页面修改，请重新读取后再保存。", 409)
            except sqlite3.IntegrityError:
                raise StoreError("该 DOI 已属于另一条文献。", 409)
        return self.public(self.document(doc_id))

    def attachments(self, doc_id):
        self.document(doc_id)
        with self.db() as db:
            return [dict(row) for row in repo.attachments(db, doc_id)]

    def _source(self, db, doc_id, source):
        repo.insert_source(
            db,
            (
                uuid.uuid4().hex,
                doc_id,
                source["provider"],
                source.get("external_id", ""),
                source.get("url", ""),
                source.get("license_hint", ""),
                time.time(),
            ),
        )

    def add_source(self, doc_id, source):
        self.document(doc_id)
        with self.db() as db:
            self._source(db, doc_id, source)
        return self.sources(doc_id)

    def source_versions(self, provider, family):
        with self.db() as db:
            rows = repo.source_versions(db, (provider, family, family, family))
        return [(row["external_id"], self.public(self.document(row["document_id"]))) for row in rows]

    def document_with_hash(self, hash_value):
        with self.db() as db:
            row = repo.document_by_hash(db, hash_value)
        return row["document_id"] if row else None

    def document_with_doi(self, doi):
        with self.db() as db:
            row = repo.document_by_doi(db, doi)
        return row["id"] if row else None

    def sources(self, doc_id):
        self.document(doc_id)
        with self.db() as db:
            return [dict(row) for row in repo.sources(db, doc_id)]

    def set_tags(self, doc_id, names):
        self.document(doc_id)
        with self.db() as db:
            repo.clear_tags(db, doc_id)
            for name in names:
                name = name.strip()
                if not name:
                    continue
                repo.insert_tag(db, (uuid.uuid4().hex, name, name.casefold()))
                tag = repo.tag_id(db, name.casefold())[0]
                repo.attach_tag(db, (doc_id, tag))
        return self.tags(doc_id)

    def tags(self, doc_id=None):
        if doc_id:
            self.document(doc_id)
        with self.db() as db:
            if doc_id:
                rows = repo.document_tags(db, doc_id)
            else:
                rows = repo.tags(db)
            return [dict(row) for row in rows]

    def create_collection(self, name, parent_id=None):
        name = name.strip()
        if not name:
            raise StoreError("收藏夹名称不能为空。", 422)
        try:
            with self.db() as db:
                if parent_id and not repo.collection_by_id(db, parent_id):
                    raise StoreError("上级收藏夹不存在。", 404)
                identity = uuid.uuid4().hex
                repo.create_collection(db, (identity, name, name.casefold(), parent_id, time.time()))
        except sqlite3.IntegrityError:
            raise StoreError("同一目录下已有该名称的收藏夹。", 409)
        return {"id": identity, "name": name, "parent_id": parent_id}

    def collections(self):
        with self.db() as db:
            return [dict(row) for row in repo.collections(db)]

    def collect(self, collection_id, doc_id):
        self.document(doc_id)
        with self.db() as db:
            if not repo.collection_by_id(db, collection_id):
                raise StoreError("收藏夹不存在。", 404)
            repo.collect(db, (collection_id, doc_id))
        return {"saved": True}

    def annotations(self, doc_id):
        self.document(doc_id)
        with self.db() as db:
            return [dict(row) for row in repo.annotations(db, doc_id)]

    def add_annotation(self, doc_id, annotation):
        document = self.document(doc_id)
        with self.db() as db:
            revision = repo.find_revision(
                db, (doc_id, annotation["revision_id"], annotation["revision_id"])
            )
            if not revision or not 1 <= annotation["page"] <= revision["page_count"]:
                raise StoreError("引用的文件版本或页码不可用。", 422)
            repo.insert_annotation(
                db,
                (
                    uuid.uuid4().hex,
                    doc_id,
                    revision["id"],
                    document["note_id"],
                    annotation["page"],
                    annotation.get("quote", ""),
                    annotation.get("comment", ""),
                    json.dumps(annotation["bbox"]) if annotation.get("bbox") else None,
                    time.time(),
                ),
            )
        return self.annotations(doc_id)

    def citations(self, doc_id):
        row = self.document(doc_id)
        self.note(doc_id)
        with self.db() as db:
            return [dict(citation) for citation in repo.citations(db, row["note_id"])]
