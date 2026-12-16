"""Local assets are authoritative; SQLite tracks identities and reading state."""

from __future__ import annotations

import os
import re
from pathlib import Path

from ..core.exceptions import StoreError
from ..storage.local_files import within


def history(root, doc_id):
    folder = within(root, f".lexivault/history/notes/{doc_id}")
    if os.name == "nt":
        folder = Path("\\\\?\\" + str(folder))
    return [
        {"id": path.stem, "modified_at": path.stat().st_mtime}
        for path in sorted(folder.glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True)[:50]
    ]


def history_note(root, doc_id, revision):
    if not re.fullmatch(r"[a-f0-9]{64}", revision):
        raise StoreError("无效的历史版本。", 404)
    path = within(root, f".lexivault/history/notes/{doc_id}/{revision}.md")
    if os.name == "nt":
        path = Path("\\\\?\\" + str(path))
    if not path.is_file():
        raise StoreError("历史版本不存在。", 404)
    from ..storage.markdown import HEADER

    return {"markdown": HEADER.sub("", path.read_text(encoding="utf-8"), count=1)}
