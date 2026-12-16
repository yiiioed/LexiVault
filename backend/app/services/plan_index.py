"""Markdown is authoritative. SQLite indexes plans; rich editor JSON is a hash-bound cache."""

import json
import re
import uuid

from ..core.exceptions import StoreError
from ..db.database import begin_write
from ..repositories import plan_repository as repo
from ..storage.local_files import digest, within
from ..storage.markdown import (
    HEADER,
    now,
    read_bytes,
    split_markdown,
)
from .plan_validation import base_plan


class PlanIndex:
    def scan(self):
        """Recognize moved files by frontmatter, preserve deleted/error records, never rewrite user MD."""
        with self.lock, self.workspace.db() as db:
            begin_write(db)
            rows = {r["id"]: dict(r) for r in repo.all_plans(db)}
            paths = {r["rel_path"]: r["id"] for r in rows.values()}
            note_rows = [dict(r) for r in repo.linked_notes(db)]
            note_paths = {r["rel_path"]: r["id"] for r in note_rows}
            note_docs = {r["document_id"]: r["id"] for r in note_rows}
            found = {}
            errors = {}
            discovered = []
            from ..storage.vault import visible_paths

            candidates = [
                p for p in visible_paths(self.root) if p.is_file() and p.suffix.lower() == ".md"
            ]
            candidates += [
                within(self.root, r["rel_path"])
                for r in rows.values()
                if r["rel_path"].startswith(".lexivault/trash/")
                and within(self.root, r["rel_path"]).is_file()
            ]
            for path in candidates:
                relative = str(path.relative_to(self.root)).replace("\\", "/")
                try:
                    safe = within(self.root, relative)
                    data = read_bytes(safe)
                    identity, title, body = split_markdown(data)
                    if identity and relative in paths and identity != paths[relative]:
                        errors[paths[relative]] = (
                            "本地文件的身份字段已改变，请恢复原标识或移走冲突文件。"
                        )
                        if identity in rows:
                            errors[identity] = "有其他文件使用了此计划的身份，请先整理。"
                        continue
                    match = HEADER.match(data.decode("utf-8-sig"))
                    linked = (
                        re.search(r"^lexivault_document: ([\w-]+)$", match.group(1), re.M)
                        if match
                        else None
                    )
                    identity = (
                        identity
                        or paths.get(relative)
                        or note_paths.get(relative)
                        or (note_docs.get(linked.group(1)) if linked else None)
                    )
                    if not identity:
                        matches = [
                            r["id"]
                            for r in rows.values()
                            if r["content_hash"] == digest(data)
                            and not within(self.root, r["rel_path"]).is_file()
                        ]
                        identity = (
                            matches[0]
                            if len(matches) == 1
                            else uuid.uuid5(
                                uuid.NAMESPACE_URL, self.workspace.id + ":plan:" + relative
                            ).hex
                        )
                    if identity in found:
                        errors[identity] = "发现多份相同身份的计划文件，请先整理副本。"
                        continue
                    found[identity] = (relative, data, title or path.stem, body)
                except (OSError, StoreError) as error:
                    if relative in paths:
                        errors[paths[relative]] = str(error)
                    else:
                        discovered.append({"path": relative, "message": str(error)})
            for identity, (relative, data, title, body) in found.items():
                if identity in errors:
                    continue
                old = rows.get(identity)
                meta = json.loads(old["metadata_json"]) if old else base_plan(identity, title)
                sha = digest(data)
                changed = (
                    not old
                    or old["content_hash"] != sha
                    or old["missing"]
                    or old["rel_path"] != relative
                )
                if not changed:
                    continue
                meta["title"] = title
                meta["updatedAt"] = now()
                revision = old["revision"] + 1 if old else 1
                self.snapshot(identity, data)
                repo.move_note(db, (relative, identity))
                repo.save_plan(
                    db, (identity, json.dumps(meta, ensure_ascii=False), relative, sha, revision)
                )
            for identity, old in rows.items():
                if identity not in found and identity not in errors and not old["missing"]:
                    repo.mark_missing(db, identity)
            self.errors = errors
            self.discovered_errors = discovered
