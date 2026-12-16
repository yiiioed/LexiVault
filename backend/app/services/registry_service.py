"""Local assets are authoritative; SQLite tracks identities and reading state."""

from __future__ import annotations

import threading
import time
from pathlib import Path

from ..core.exceptions import StoreError
from ..db.database import begin_write, connect
from ..db.registry_migrations import migrate_registry
from ..repositories import registry_repository as repo
from ..services.workspace_service import Workspace


class Registry:
    def __init__(self, data_dir: Path):
        self.root = data_dir.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / "workspaces.json"
        self.database = self.root / "app.sqlite"
        if self.database.is_symlink():
            raise StoreError("应用数据库不能是符号链接。")
        self.lock = threading.RLock()
        self.items = {}
        entries = migrate_registry(self.database, self.path)
        for item in entries:
            root = Path(item["root_path"])
            if (root / ".lexivault" / "library.sqlite").exists() or (root / "library.sqlite").exists():
                workspace = Workspace(root)
                self.items[workspace.id] = workspace

    @staticmethod
    def _overlaps(first, second):
        return first == second or first.is_relative_to(second) or second.is_relative_to(first)

    def _check_root(self, db, root, existing_id=None):
        # Check before opening or initializing a directory: a denied import must not modify it.
        managed = self.root / "workspaces"
        if (
            root == self.root
            or self.root.is_relative_to(root)
            or root == managed
            or (root.is_relative_to(self.root) and not root.is_relative_to(managed))
        ):
            raise StoreError("不能把应用配置目录登记为工作空间，请选择独立的资料目录。", 409)
        for row in repo.roots(db):
            if row["id"] == existing_id:
                continue
            other = Path(row["root_path"]).resolve()
            # Ignore stale registrations without workspace metadata.
            if (
                row["id"] not in self.items
                and not (other / ".lexivault").exists()
                and not (other / "library.sqlite").exists()
            ):
                continue
            if self._overlaps(root, other):
                raise StoreError(
                    "该目录与已登记的工作空间重叠，请选择独立目录。", 409, code="workspaceOverlap"
                )

    def add(self, root, name=None, user_id=None):
        with self.lock:
            root = Path(root).resolve()
            with connect(self.database) as db:
                rows = repo.registered(db)
                existing = next((row for row in rows if Path(row["root_path"]).resolve() == root), None)
                self._check_root(db, root, existing["id"] if existing else None)
            workspace = Workspace(root, name)
            with connect(self.database) as db:
                begin_write(db)
                collision = repo.root_by_id(db, workspace.id)
                if collision and Path(collision["root_path"]).resolve() != root:
                    raise StoreError("工作空间标识与其他目录重复，请使用原目录。", 409)
                self._check_root(db, root, workspace.id)
                repo.register(db, (workspace.id, workspace.name, str(workspace.root), time.time()))
                if user_id:
                    self._record_open(db, workspace.id, user_id)
            self.items = {
                key: item
                for key, item in self.items.items()
                if item.root != workspace.root or key == workspace.id
            }
            # A shared directory uses one Workspace lock for edits from all local accounts.
            return self.items.setdefault(workspace.id, workspace)

    @staticmethod
    def _record_open(db, identity, user_id):
        opened_at = time.time()
        repo.mark_open(db, (opened_at, user_id, identity))
        repo.remember_open(db, (user_id, identity, opened_at))
        repo.set_current(db, (user_id, identity))

    def mark_open(self, identity, user_id=None):
        workspace = self.authorized(identity, user_id) if user_id else self.get(identity)
        with connect(self.database) as db:
            if user_id:
                self._record_open(db, identity, user_id)
            else:
                repo.touch(db, (time.time(), identity))
        return workspace.info()

    def create(self, parent, name, user_id=None):
        from ..storage.vault import relative_path

        name = name.strip()
        if not name or len(name) > 80:
            raise StoreError("请输入 1 至 80 个字符的工作空间名称。")
        if relative_path(name) != name or "/" in name:
            raise StoreError("工作空间名称只能是一个文件夹名。", 422)
        parent = parent.resolve()
        if not parent.is_dir():
            raise StoreError("选择的保存位置已不存在，请重新选择。", 404)
        root = parent / name
        with self.lock:
            with connect(self.database) as db:
                self._check_root(db, root)
            try:
                root.mkdir()
            except FileExistsError as error:
                raise StoreError(
                    "该位置已有同名文件或文件夹。请更换名称，或使用“打开工作空间”。", 409
                ) from error
            except OSError as error:
                raise StoreError("无法创建文件夹，请检查保存位置和写入权限。", 403) from error
            try:
                return self.add(root, name, user_id)
            except Exception:
                # Remove the new directory only if initialization left it empty.
                try:
                    root.rmdir()
                except OSError:
                    pass
                raise

    def authorized(self, identity, user_id):
        with connect(self.database) as db:
            row = repo.authorized(db, (user_id, identity))
        if not row:
            raise StoreError("工作空间不存在或无权访问。", 404, code="workspaceUnavailable")
        return self.get(identity)

    def opened(self, user_id):
        with connect(self.database) as db:
            rows = repo.opened(db, user_id)
        return [
            self.get(row["workspace_id"]).info() for row in rows if row["workspace_id"] in self.items
        ]

    def current(self, user_id):
        with connect(self.database) as db:
            row = repo.current(db, user_id)
        if row:
            try:
                return self.authorized(row[0], user_id).info()
            except StoreError:
                pass
        spaces = self.opened(user_id)
        return spaces[0] if spaces else None

    def get(self, identity):
        try:
            return self.items[identity]
        except KeyError:
            raise StoreError("工作空间不存在，请重新选择。", 404)
