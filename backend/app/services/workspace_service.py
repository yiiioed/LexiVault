"""Local assets are authoritative; SQLite tracks identities and reading state."""

from __future__ import annotations

import threading
from pathlib import Path

from ..core.exceptions import StoreError
from ..db.database import connect
from ..db.migrations import WORKSPACE_VERSION, migrate_workspace
from ..repositories import workspace_repository as repo
from ..services.catalog_service import CatalogService
from ..services.document_service import DocumentService
from ..services.job_service import JobService
from ..services.note_service import NoteService


class Workspace(DocumentService, NoteService, CatalogService, JobService):
    """One workspace owns the shared lock, root and connection factory for its domain services."""

    def __init__(self, root: Path, name=None):
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        database = self.root / ".lexivault" / "library.sqlite"
        if database.is_symlink():
            raise StoreError("工作空间数据库不能是符号链接。")
        try:
            self.migration_backup = migrate_workspace(self.root, name)
        except ValueError as error:
            raise StoreError(str(error)) from error
        with self.db() as db:
            self.id = repo.identity(db)[0]
            self.name = repo.name(db)[0]
        if self.migration_backup:
            for document in self.documents():
                try:
                    self.note(document["id"])
                except (StoreError, OSError):
                    # An unreadable external note remains untouched and can be repaired later.
                    pass

    def db(self):
        return connect(self.root / ".lexivault" / "library.sqlite")

    def info(self):
        return {
            "id": self.id,
            "name": self.name,
            "path": str(self.root),
            "schema_version": WORKSPACE_VERSION,
            "layout": "files",
        }
