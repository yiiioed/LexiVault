"""Local assets are authoritative; SQLite tracks identities and reading state."""

from __future__ import annotations

import time
import uuid

from ..core.exceptions import StoreError
from ..db.database import begin_write
from ..repositories import job_repository as repo


class JobService:
    def enqueue_job(self, kind, document_id=None):
        if kind not in {"download", "parse", "index"}:
            raise StoreError("不支持的任务类型。", 422)
        if document_id:
            self.document(document_id)
        identity, now = uuid.uuid4().hex, time.time()
        with self.db() as db:
            repo.insert_job(db, (identity, kind, document_id, now, now))
        return identity

    def transition_job(self, job_id, status, stage="", error_code=None, error_message=None):
        allowed = {
            "queued": {"running", "cancelled"},
            "running": {"succeeded", "failed", "cancelled"},
            "failed": {"queued"},
            "cancelled": set(),
            "succeeded": set(),
        }
        with self.db() as db:
            begin_write(db)
            row = repo.by_id(db, job_id)
            if not row:
                raise StoreError("任务不存在。", 404)
            if status not in allowed[row["status"]]:
                raise StoreError("任务状态已变化，无法执行该转换。", 409)
            repo.transition(
                db,
                (
                    status,
                    stage,
                    error_code,
                    error_message,
                    int(status == "queued"),
                    time.time() if status == "running" else None,
                    time.time(),
                    job_id,
                ),
            )

    def jobs(self):
        with self.db() as db:
            return [dict(row) for row in repo.list_jobs(db)]
