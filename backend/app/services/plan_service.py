"""Markdown is authoritative. SQLite indexes plans; rich editor JSON is a hash-bound cache."""

import json
import re
import time
from pathlib import Path

from ..core.exceptions import StoreError
from ..db.database import begin_write
from ..repositories import plan_repository as repo
from ..storage.local_files import atomic_write, digest, within
from ..storage.markdown import (
    HEADER,
    MAX_TEXT,
    paper_links,
    read_bytes,
    split_markdown,
    validate_id,
)
from .plan_index import PlanIndex
from .plan_validation import base_plan, validate_plan


class PlanStore(PlanIndex):
    def __init__(self, workspace):
        self.workspace = workspace
        self.root = workspace.root
        self.lock = workspace.lock
        for folder in (".lexivault/plan-docs", ".lexivault/history/plans"):
            within(self.root, folder).mkdir(parents=True, exist_ok=True)

    def cache_path(self, identity):
        return within(self.root, f".lexivault/plan-docs/{validate_id(identity)}.json")

    def snapshot(self, identity, data):
        path = within(self.root, f".lexivault/history/plans/{validate_id(identity)}/{digest(data)}.md")
        if not path.exists():
            atomic_write(path, data)

    def all(self):
        from ..storage.recycle import active_deleted_paths, is_recycled

        self.scan()
        deleted = active_deleted_paths(self.workspace)
        result = []
        with self.workspace.db() as db:
            rows = [dict(r) for r in repo.all_plans(db)]
        for row in rows:
            if row["missing"] and is_recycled(row["rel_path"], deleted):
                continue
            p = json.loads(row["metadata_json"])
            p.update(
                revision=row["revision"],
                relative_path=row["rel_path"],
                local_path=str(within(self.root, row["rel_path"])),
                missing=bool(row["missing"]),
                external_error=self.errors.get(row["id"], ""),
            )
            cache = {}
            try:
                cache = json.loads(self.cache_path(row["id"]).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
            p["doc"] = cache.get("doc", {"type": "doc", "content": [{"type": "paragraph"}]})
            if (
                not p["missing"]
                and not p["external_error"]
                and cache.get("content_hash") != row["content_hash"]
            ):
                try:
                    data = read_bytes(within(self.root, row["rel_path"]))
                    _, _, p["external_markdown"] = split_markdown(data)
                    # Recheck on a later scan if another editor changed the file mid-read.
                    if digest(data) != row["content_hash"]:
                        p["external_error"] = "文件仍在被外部程序修改，请稍后重载。"
                        p.pop("external_markdown", None)
                except (OSError, StoreError) as error:
                    p["external_error"] = str(error)
            result.append(p)
        return sorted(result, key=lambda p: p["updatedAt"], reverse=True)

    def filename(self, plan, old=None):
        from ..storage.vault import unique_path, user_path

        if old:
            previous = json.loads(old["metadata_json"])
            if bool(previous.get("deletedAt")) == bool(plan.get("deletedAt")):
                return old["rel_path"]
            if plan.get("deletedAt"):
                return ".lexivault/trash/plans/" + plan["id"] + "/" + Path(old["rel_path"]).name
            return previous.get("_trash_original") or Path(old["rel_path"]).name
        title = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", plan["title"]).strip(" .")[:100] or "未命名文档"
        if plan.get("target_path"):
            path = user_path(self.root, plan["target_path"])
            if path.suffix.lower() != ".md" or not path.parent.is_dir():
                raise StoreError("请选择已有文件夹内的 Markdown 路径。", 422)
            return path.relative_to(self.root).as_posix()
        path = unique_path(self.root, plan.get("directory", ""), title + ".md")
        return path.relative_to(self.root).as_posix()

    def save_batch(self, entries, files, only_new=False):
        if not 1 <= len(entries) <= 2000:
            raise StoreError("计划批次无效。", 422)
        total = 0
        for entry in entries:
            validate_plan(entry["plan"])
            if (
                not isinstance(entry.get("expected_revision"), int)
                or entry["expected_revision"] < 0
                or not isinstance(entry.get("markdown"), str)
            ):
                raise StoreError("保存版本或正文无效。", 422)
            total += len(entry["markdown"].encode())
            if len(entry["markdown"].encode()) > MAX_TEXT:
                raise StoreError("计划正文过大。", 413)
        if len({entry["plan"]["id"] for entry in entries}) != len(entries):
            raise StoreError("计划身份重复。", 422)
        if total > 100 * 1024 * 1024:
            raise StoreError("批次正文超过 100 MiB。", 413)
        file_ids = set()
        for meta, data in files:
            validate_id(meta.get("id"))
            validate_id(meta.get("planId"))
            if (
                meta["id"] in file_ids
                or meta["planId"] not in {e["plan"]["id"] for e in entries}
                or not isinstance(meta.get("name"), str)
                or len(meta["name"]) > 255
                or len(data) > 50 * 1024 * 1024
                or meta.get("size") != len(data)
            ):
                raise StoreError("附件格式、大小或归属无效。", 422)
            if meta["id"] not in next(
                e["plan"]["attachmentIds"] for e in entries if e["plan"]["id"] == meta["planId"]
            ):
                raise StoreError("上传附件未被所属计划引用。", 422)
            file_ids.add(meta["id"])
        with self.lock:
            self.scan()
            journal = []

            def write(path, data):
                old = path.read_bytes() if path.exists() else None
                journal.append((path, old, digest(data)))
                atomic_write(path, data)

            try:
                with self.workspace.db() as db:
                    begin_write(db)
                    prepared = []
                    for entry in entries:
                        p = entry["plan"]
                        old = repo.plan_by_id(db, p["id"])
                        if (old and only_new) or (old["revision"] if old else 0) != entry[
                            "expected_revision"
                        ]:
                            raise StoreError(
                                "计划已被其他编辑器修改，草稿已保留。请另存副本或载入本地版本。", 409
                            )
                        if old and (old["missing"] or p["id"] in self.errors):
                            raise StoreError(
                                "本地文件已删除、不可读或身份重复。请恢复文件，或将草稿另存副本。", 409
                            )
                        oldpath = within(self.root, old["rel_path"]) if old else None
                        olddata = read_bytes(oldpath) if old else None
                        if old and digest(olddata) != old["content_hash"]:
                            raise StoreError("保存前检测到外部修改，请先处理冲突。", 409)
                        relative = self.filename(p, old)
                        destination = within(self.root, relative)
                        if (not old or relative != old["rel_path"]) and destination.exists():
                            raise StoreError("目标文件已存在，未覆盖原文件。", 409)
                        for identity in p["attachmentIds"]:
                            existing = repo.file_owner(db, identity)
                            supplied = next((m for m, _ in files if m["id"] == identity), None)
                            if (
                                existing
                                and existing["plan_id"] != p["id"]
                                or not existing
                                and (not supplied or supplied["planId"] != p["id"])
                            ):
                                raise StoreError("计划引用了不属于它的附件。", 422)
                        metadata = {k: p.get(k) for k in base_plan(p["id"], p["title"])}
                        metadata["sample"] = False
                        if old:
                            previous = json.loads(old["metadata_json"])
                            if p.get("deletedAt") and not previous.get("deletedAt"):
                                metadata["_trash_original"] = old["rel_path"]
                            elif previous.get("_trash_original"):
                                metadata["_trash_original"] = previous["_trash_original"]
                        prefix = f"---\nlexivault_plan: {p['id']}\n---\n"
                        if olddata:
                            oldtext = olddata.decode("utf-8-sig")
                            header = HEADER.match(oldtext)
                            # Only the reader can intentionally remove a reading-note citation.
                            if (
                                "paper://" in oldtext
                                and repo.is_reading_note(db, p["id"])
                                and paper_links(oldtext[header.end() :] if header else oldtext)
                                - paper_links(entry["markdown"])
                            ):
                                raise StoreError(
                                    "保存会丢失论文批注链接，已保留原文件。请在文献阅读中编辑这份笔记。",
                                    409,
                                )
                            if header:
                                prefix = header.group(0)
                                if not re.search(r"^lexivault_plan:", header.group(1), re.M):
                                    prefix = prefix.replace("---", f"---\nlexivault_plan: {p['id']}", 1)
                        data = (prefix.rstrip("\r\n") + "\n" + entry["markdown"]).encode("utf-8")
                        prepared.append(
                            (p, old, oldpath, olddata, relative, destination, metadata, data)
                        )
                    for p, old, oldpath, olddata, relative, destination, metadata, data in prepared:
                        if olddata is not None:
                            if read_bytes(oldpath) != olddata:
                                raise StoreError("写入前检测到外部修改，未覆盖原文件。", 409)
                            self.snapshot(p["id"], olddata)
                        write(
                            self.cache_path(p["id"]),
                            json.dumps(
                                {"content_hash": digest(data), "doc": p["doc"]}, ensure_ascii=False
                            ).encode(),
                        )
                        write(destination, data)
                        revision = (old["revision"] if old else 0) + 1
                        repo.save_plan(
                            db,
                            (
                                p["id"],
                                json.dumps(metadata, ensure_ascii=False),
                                relative,
                                digest(data),
                                revision,
                            ),
                        )
                        repo.move_note(db, (relative, p["id"]))
                        if oldpath and oldpath != destination:
                            # Move to/from trash only after the replacement exists.
                            if read_bytes(oldpath) != olddata:
                                raise StoreError("移动前检测到外部修改。", 409)
                            journal.append((oldpath, olddata, None))
                            oldpath.unlink()
                        if old and bool(json.loads(old["metadata_json"]).get("deletedAt")) != bool(
                            p.get("deletedAt")
                        ):
                            if p.get("deletedAt"):
                                repo.remember_trash(
                                    db,
                                    (
                                        "plan:" + p["id"],
                                        old["rel_path"],
                                        relative,
                                        json.dumps({p["id"]: None}),
                                        time.time(),
                                    ),
                                )
                            else:
                                repo.forget_trash(db, old["rel_path"])
                        self.snapshot(p["id"], data)
                    for meta, data in files:
                        old = repo.file_by_id(db, meta["id"])
                        if old:
                            if old["plan_id"] != meta["planId"] or old["content_hash"] != digest(data):
                                raise StoreError("附件身份冲突，原件未覆盖。", 409)
                            continue
                        filename = (
                            re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", meta["name"]).strip(" .")[:100]
                            or "attachment"
                        )
                        from ..storage.vault import unique_path

                        owner = next(item for item in prepared if item[0]["id"] == meta["planId"])
                        directory = meta.get("directory", Path(owner[4]).parent.as_posix())
                        if directory == ".":
                            directory = ""
                        target = unique_path(self.root, directory, filename)
                        relative = target.relative_to(self.root).as_posix()
                        if target.exists():
                            raise StoreError("附件路径已有文件，未覆盖。", 409)
                        write(target, data)
                        clean = {
                            k: meta.get(k) for k in ("id", "planId", "name", "type", "size", "createdAt")
                        }
                        repo.insert_file(
                            db,
                            (
                                meta["id"],
                                meta["planId"],
                                json.dumps(clean, ensure_ascii=False),
                                relative,
                                digest(data),
                            ),
                        )
            except Exception:
                for path, old, ours in reversed(journal):
                    try:
                        if ours is None:
                            if not path.exists():
                                atomic_write(path, old)
                        elif path.exists() and digest(path.read_bytes()) == ours:
                            if old is None:
                                path.unlink()
                            else:
                                atomic_write(path, old)
                    except OSError:
                        pass
                raise
        identities = {entry["plan"]["id"] for entry in entries}
        return [p for p in self.all() if p["id"] in identities]

    def files(self):
        with self.workspace.db() as db:
            rows = [dict(r) for r in repo.all_files(db)]
        result = []
        for row in rows:
            path = within(self.root, row["rel_path"])
            try:
                stat = path.stat()
                version = f"{stat.st_mtime_ns}:{stat.st_size}"
                missing = not path.is_file()
            except OSError:
                version = "missing"
                missing = True
            result.append(
                json.loads(row["metadata_json"]) | {"missing": missing, "disk_version": version}
            )
        return result

    def file(self, identity):
        with self.workspace.db() as db:
            row = repo.file_by_id(db, validate_id(identity))
        if not row:
            raise StoreError("附件不存在。", 404)
        path = within(self.root, row["rel_path"])
        if not path.is_file():
            raise StoreError("附件文件已被删除，其他计划内容仍保留。", 404)
        if digest(read_bytes(path, 50 * 1024 * 1024)) != row["content_hash"]:
            raise StoreError("原始附件已被外部替换，请重新导入作为新附件。", 409)
        return path, json.loads(row["metadata_json"])

    def preference(self, key, value=None, write=False):
        if not isinstance(key, str) or len(key) > 300:
            raise StoreError("设置名称无效。", 422)
        with self.workspace.db() as db:
            if write:
                data = json.dumps(value, ensure_ascii=False)
                if len(data) > 10000:
                    raise StoreError("设置过大。", 413)
                repo.save_preference(db, (key, data))
                return value
            row = repo.preference(db, key)
            return json.loads(row[0]) if row else None

    def remove_file(self, file_id, expected_revision):
        with self.lock:
            self.scan()
            with self.workspace.db() as db:
                begin_write(db)
                file = repo.file_by_id(db, file_id)
                if not file:
                    raise StoreError("附件不存在。", 404)
                plan = repo.plan_by_id(db, file["plan_id"])
                if plan["revision"] != expected_revision or plan["missing"] or plan["id"] in self.errors:
                    raise StoreError("计划已被修改，未解除附件关联。请先重载。", 409)
                meta = json.loads(plan["metadata_json"])
                meta["attachmentIds"] = [
                    identity for identity in meta["attachmentIds"] if identity != file_id
                ]
                repo.update_metadata(db, (json.dumps(meta, ensure_ascii=False), plan["id"]))
                # Unlink in the application only. Never erase the user's local original.
                repo.delete_file(db, file_id)
        return {"removed": True}
