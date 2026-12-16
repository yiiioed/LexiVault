"""SQLite operations for registry. Callers supply the active connection."""


def roots(db):
    return db.execute("SELECT id,root_path FROM workspace_registry")


def registered(db):
    return db.execute("SELECT * FROM workspace_registry").fetchall()


def root_by_id(db, value):
    return db.execute("SELECT root_path FROM workspace_registry WHERE id=?", (value,)).fetchone()


def register(db, params):
    return db.execute(
        """INSERT INTO workspace_registry(id,name,root_path,last_opened_at) VALUES(?,?,?,?)
                    ON CONFLICT(id) DO UPDATE SET name=excluded.name,root_path=excluded.root_path,last_opened_at=excluded.last_opened_at""",
        params,
    )


def mark_open(db, params):
    return db.execute("UPDATE workspace_registry SET last_opened_at=?,last_user_id=? WHERE id=?", params)


def remember_open(db, params):
    return db.execute(
        """INSERT INTO user_workspace_history(user_id,workspace_id,opened_at) VALUES(?,?,?)
            ON CONFLICT(user_id,workspace_id) DO UPDATE SET opened_at=excluded.opened_at""",
        params,
    )


def set_current(db, params):
    return db.execute(
        """INSERT INTO user_workspace_state VALUES(?,?)
            ON CONFLICT(user_id) DO UPDATE SET workspace_id=excluded.workspace_id""",
        params,
    )


def touch(db, params):
    return db.execute("UPDATE workspace_registry SET last_opened_at=? WHERE id=?", params)


def authorized(db, params):
    return db.execute(
        "SELECT 1 FROM user_workspace_history WHERE user_id=? AND workspace_id=?", params
    ).fetchone()


def opened(db, user_id):
    return db.execute(
        "SELECT workspace_id FROM user_workspace_history WHERE user_id=? ORDER BY opened_at DESC, workspace_id",
        (user_id,),
    ).fetchall()


def current(db, user_id):
    return db.execute(
        "SELECT workspace_id FROM user_workspace_state WHERE user_id=?", (user_id,)
    ).fetchone()
