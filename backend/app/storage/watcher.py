from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from watchfiles import awatch

from ..common.constants import NOTE_HEADER
from ..core.exceptions import StoreError
from ..storage.local_files import atomic_write, within

logger = logging.getLogger(__name__)


def create_watcher(registry):
    watchers = {}
    listeners = {}
    note_versions = {}

    async def notify(workspace_id):
        for queue in tuple(listeners.get(workspace_id, set())):
            if queue.empty():
                queue.put_nowait({"type": "workspace_changed"})

    def observe(workspace):
        changed = False
        for document in workspace.documents():
            key = (workspace.id, document["id"])
            try:
                note = workspace.note(document["id"])
                old = note_versions.get(key)
                if old and old["revision"] != note["revision"]:
                    changed = True
                    if not old["missing"] and old["revision"] != "uncreated":
                        path = within(
                            workspace.root,
                            f".lexivault/history/notes/{document['id']}/{old['revision']}.md",
                        )
                        if not path.exists():
                            atomic_write(
                                path,
                                (NOTE_HEADER.format(id=document["id"]) + old["markdown"]).encode(
                                    "utf-8"
                                ),
                            )
                note_versions[key] = note
            except (StoreError, OSError):
                # Notify clients so invalid encoding/deletions are visible, never replace drafts.
                changed = True
        return changed

    async def watch(workspace):
        await asyncio.to_thread(observe, workspace)
        try:
            async for changes in awatch(
                str(workspace.root), debounce=150, rust_timeout=1500, yield_on_timeout=True
            ):
                changed = await asyncio.to_thread(observe, workspace)
                visible_changes = [
                    change
                    for change in changes
                    if ".lexivault" not in Path(change[1]).relative_to(workspace.root).parts
                ]
                if changed or visible_changes:
                    await notify(workspace.id)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Workspace watcher stopped")
            for queue in listeners.get(workspace.id, set()):
                if queue.empty():
                    queue.put_nowait({"type": "watcher_error"})

    def start_watcher(workspace):
        if workspace.id not in watchers:
            watchers[workspace.id] = asyncio.create_task(watch(workspace))

    @asynccontextmanager
    async def lifespan(app):
        for workspace in registry.items.values():
            start_watcher(workspace)
        yield
        for task in watchers.values():
            task.cancel()
        for task in watchers.values():
            with suppress(asyncio.CancelledError):
                await task

    return lifespan, notify, start_watcher, listeners
