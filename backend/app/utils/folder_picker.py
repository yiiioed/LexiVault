"""Pick a local folder for a workspace.

The bundled Python ships without tkinter, so on Windows the folder dialog uses
the installed pywin32 ``Shell.Application.BrowseForFolder`` COM API directly
(no subprocess, no tkinter).  A tkinter helper remains as a fallback for
environments where pywin32 is unavailable.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from ..core.config import PACKAGE_NAME, PROJECT_DIR
from ..core.exceptions import StoreError

BIF_RETURNONLYFSDIRS = 0x0001
BIF_EDITBOX = 0x0010
BIF_NEWDIALOGSTYLE = 0x0040


def _pick_windows(title: str) -> Path | None:
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    try:
        shell = win32com.client.Dispatch("Shell.Application")
        folder = shell.BrowseForFolder(
            0,
            title or "选择 LexiVault 工作空间目录",
            BIF_RETURNONLYFSDIRS | BIF_EDITBOX | BIF_NEWDIALOGSTYLE,
            0,
        )
        if folder is None:
            return None
        selected = folder.Self.Path
        return Path(selected) if selected else None
    except StoreError:
        raise
    except Exception as error:
        raise StoreError("无法打开目录选择窗口，请检查本地服务是否可使用桌面。", 503) from error
    finally:
        pythoncom.CoUninitialize()


def _pick_tk(title: str) -> Path | None:
    try:
        result = subprocess.run(
            [sys.executable, "-m", f"{PACKAGE_NAME}.app.utils.pick_folder", title],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=180,
            cwd=str(PROJECT_DIR),
        )
    except subprocess.TimeoutExpired as error:
        raise StoreError("目录选择已超时，请重试。", 408) from error
    if result.returncode != 0:
        raise StoreError("无法打开目录选择窗口，请检查本地服务是否可使用桌面。", 503)
    selected = json.loads(result.stdout)
    return Path(selected) if selected else None


def select_workspace_directory(title: str) -> Path | None:
    if os.name == "nt":
        try:
            return _pick_windows(title)
        except ImportError:
            pass
    return _pick_tk(title)
