"""Workspace registration and workspace-owned conversations, independent of browser and account identity."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from ..core.config import PACKAGE_NAME, PROJECT_DIR
from ..core.exceptions import StoreError


def select_workspace_directory(title: str) -> Path | None:
    try:
        result = subprocess.run(
            [sys.executable, "-m", f"{PACKAGE_NAME}.app.utils.pick_folder", title],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=180,
            cwd=str(PROJECT_DIR),
        )
    except subprocess.TimeoutExpired:
        raise StoreError("目录选择已超时，请重试。", 408)
    if result.returncode:
        raise StoreError("无法打开目录选择窗口，请检查本地服务是否可使用桌面。", 503)
    selected = json.loads(result.stdout)
    return Path(selected) if selected else None
