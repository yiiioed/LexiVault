"""Local assets are authoritative; SQLite tracks identities and reading state."""

from __future__ import annotations

import json
import time

from ..core.exceptions import StoreError
from ..db.database import backup, connect, tables


def migrate_registry(database, legacy_path):
    with connect(database) as db:
        if tables(db):
            if "app_meta" not in tables(db):
                raise StoreError("应用目录中存在其他数据库。")
            version = db.execute("SELECT value FROM app_meta WHERE key='schema_version'").fetchone()
            if version and int(version[0]) > 3:
                raise StoreError("应用数据库来自更新版本，请升级程序。")
            if version and int(version[0]) in {1, 2}:
                backup(database, f"v{version[0]}")
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS app_meta(key TEXT PRIMARY KEY,value TEXT NOT NULL)")
        db.execute("""CREATE TABLE IF NOT EXISTS workspace_registry(
                id TEXT PRIMARY KEY,name TEXT NOT NULL,root_path TEXT NOT NULL UNIQUE,
                last_opened_at REAL NOT NULL,last_user_id TEXT)""")
        imported = db.execute("SELECT value FROM app_meta WHERE key='legacy_json_imported'").fetchone()
        if not imported:
            for item in (
                json.loads(legacy_path.read_text(encoding="utf-8")) if legacy_path.exists() else []
            ):
                db.execute(
                    "INSERT OR IGNORE INTO workspace_registry(id,name,root_path,last_opened_at,last_user_id) VALUES(?,?,?,?,NULL)",
                    (item["id"], item["name"], item["path"], time.time()),
                )
            db.execute("INSERT INTO app_meta VALUES('legacy_json_imported','1')")
        db.execute("""CREATE TABLE IF NOT EXISTS user_workspace_state(
            user_id TEXT PRIMARY KEY,workspace_id TEXT NOT NULL REFERENCES workspace_registry(id) ON DELETE CASCADE)""")
        db.execute("""CREATE TABLE IF NOT EXISTS user_workspace_history(
            user_id TEXT NOT NULL,
            workspace_id TEXT NOT NULL REFERENCES workspace_registry(id) ON DELETE CASCADE,
            opened_at REAL NOT NULL,
            PRIMARY KEY(user_id, workspace_id))""")
        version = db.execute("SELECT value FROM app_meta WHERE key='schema_version'").fetchone()
        if version and int(version[0]) > 3:
            raise StoreError("应用数据库来自更新版本，请升级程序。")
        if version and int(version[0]) < 3:
            columns = {row["name"] for row in db.execute("PRAGMA table_info(workspace_registry)")}
            if "owner_user_id" in columns:
                db.execute("""INSERT OR IGNORE INTO user_workspace_history
                    SELECT owner_user_id,id,last_opened_at FROM workspace_registry
                    WHERE owner_user_id IS NOT NULL""")
            db.execute("""INSERT OR IGNORE INTO user_workspace_history
                SELECT state.user_id,state.workspace_id,space.last_opened_at
                FROM user_workspace_state AS state
                JOIN workspace_registry AS space ON space.id=state.workspace_id""")
        db.execute("INSERT OR REPLACE INTO app_meta VALUES('schema_version','3')")
        entries = [
            dict(row)
            for row in db.execute("SELECT * FROM workspace_registry ORDER BY last_opened_at DESC")
        ]
    return entries
