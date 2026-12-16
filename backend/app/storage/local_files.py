"""Local assets are authoritative; SQLite tracks identities and reading state."""

from __future__ import annotations

import hashlib
import os
import uuid
from pathlib import Path

from ..core.exceptions import StoreError


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def atomic_write(path: Path, data: bytes):
    """Use a same-directory temporary file; never truncate the current note."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "nt" and not str(path).startswith("\\\\?\\"):
        path = Path("\\\\?\\" + str(path.resolve()))
    temp = path.with_name(f".lv-{uuid.uuid4().hex[:12]}.tmp")
    try:
        with temp.open("xb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def within(root: Path, relative: str) -> Path:
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()) or path == root.resolve():
        raise StoreError("文件路径不在当前工作空间内。", 403)
    return path
