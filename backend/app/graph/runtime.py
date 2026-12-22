"""Runtime services for the theme graph: per-account SQLite workspaces + shared vocabulary."""

from __future__ import annotations

import threading
from pathlib import Path

from .library import library, scan
from .store import Store
from .vocabulary import VocabularyService


class GraphRuntime:
    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir).resolve()
        self.root = self.data_dir / "graph"
        self.store = Store(self.root)
        self.vocabulary = VocabularyService(self.root)
        self._locks: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()
        self._stopped = threading.Event()
        self._thread: threading.Thread | None = None

    def lock_for(self, owner: str) -> threading.Lock:
        with self._guard:
            lock = self._locks.get(owner)
            if lock is None:
                lock = self._locks[owner] = threading.Lock()
            return lock

    def start_poll(self):
        """Rescan accounts whose library is in local_pdf mode (best effort, mirrors S5 poll)."""
        if self._thread is not None:
            return self.stop_poll
        thread = threading.Thread(target=self._poll, name="graph-local-scan", daemon=True)
        self._thread = thread
        thread.start()
        return self.stop_poll

    def stop_poll(self):
        self._stopped.set()
        if self._thread is not None:
            self._thread.join(3)
            self._thread = None

    def _poll(self):
        tick = 0
        while not self._stopped.wait(5):
            tick += 1
            for owner in list(self.store.owners):
                lock = self.lock_for(owner)
                if not lock.acquire(blocking=False):
                    continue
                try:
                    with self.store.transaction(owner) as db:
                        enabled = library(db)["mode"] == "local_pdf"
                    if enabled:
                        with self.store.transaction(owner, True) as db:
                            scan(db, self.store, force=tick % 12 == 0)
                except Exception as error:  # keep polling other accounts
                    print(
                        "Graph local scan retry:",
                        type(error).__name__,
                        str(error)[:200],
                        flush=True,
                    )
                finally:
                    lock.release()
