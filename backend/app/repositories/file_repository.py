"""SQLite operations for file. Callers supply the active connection."""


def plan_paths(db):
    return db.execute("SELECT id,rel_path FROM plans WHERE missing=0")


def reading_links(db):
    return db.execute("SELECT id,document_id FROM notes WHERE kind='reading'")


def paper_paths(db):
    return db.execute("SELECT rel_path,document_id FROM attachments")


PATH_TABLES = ("plans", "notes", "attachments", "plan_files")


def indexed_paths(db, table):
    if table not in PATH_TABLES:
        raise ValueError("Unsupported path table")
    return db.execute(f"SELECT id,rel_path FROM {table}").fetchall()


def update_path(db, table, path, identity):
    if table not in PATH_TABLES:
        raise ValueError("Unsupported path table")
    extra = ",revision=revision+1" if table == "plans" else ""
    db.execute(f"UPDATE {table} SET rel_path=?{extra} WHERE id=?", (path, identity))


def plans(db):
    return db.execute("SELECT id,rel_path,metadata_json FROM plans").fetchall()


def update_metadata(db, params):
    return db.execute("UPDATE plans SET metadata_json=? WHERE id=?", params)


def insert_trash(db, params):
    return db.execute("INSERT INTO file_trash VALUES(?,?,?,?,?)", params)


def list_trash(db):
    return db.execute("SELECT id,original_path,created_at FROM file_trash ORDER BY created_at DESC")


def trash_by_id(db, identity):
    return db.execute("SELECT * FROM file_trash WHERE id=?", (identity,)).fetchone()


def metadata(db, plan_id):
    return db.execute("SELECT metadata_json FROM plans WHERE id=?", (plan_id,)).fetchone()


def delete_trash(db, identity):
    return db.execute("DELETE FROM file_trash WHERE id=?", (identity,))
