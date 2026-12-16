"""SQLite operations for recycle. Callers supply the active connection."""


def deleted_paths(db, DELETED_PATHS_KEY):
    return db.execute(
        "SELECT value_json FROM workspace_settings WHERE key=?", (DELETED_PATHS_KEY,)
    ).fetchone()


def save_deleted_paths(db, params):
    return db.execute("INSERT OR REPLACE INTO workspace_settings VALUES(?,?)", params)
