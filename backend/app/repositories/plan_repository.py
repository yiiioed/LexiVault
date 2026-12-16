"""SQLite operations for plan. Callers supply the active connection."""


def all_plans(db):
    return db.execute("SELECT * FROM plans")


def linked_notes(db):
    return db.execute("SELECT id,document_id,rel_path FROM notes")


def move_note(db, params):
    return db.execute("UPDATE notes SET rel_path=? WHERE id=?", params)


def save_plan(db, params):
    return db.execute(
        "INSERT INTO plans VALUES(?,?,?,?,?,0) ON CONFLICT(id) DO UPDATE SET metadata_json=excluded.metadata_json,rel_path=excluded.rel_path,content_hash=excluded.content_hash,revision=excluded.revision,missing=0",
        params,
    )


def mark_missing(db, identity):
    return db.execute("UPDATE plans SET missing=1,revision=revision+1 WHERE id=?", (identity,))


def plan_by_id(db, value):
    return db.execute("SELECT * FROM plans WHERE id=?", (value,)).fetchone()


def file_owner(db, identity):
    return db.execute("SELECT plan_id FROM plan_files WHERE id=?", (identity,)).fetchone()


def is_reading_note(db, value):
    return db.execute("SELECT 1 FROM notes WHERE id=? AND kind='reading'", (value,)).fetchone()


def remember_trash(db, params):
    return db.execute("INSERT OR REPLACE INTO file_trash VALUES(?,?,?,?,?)", params)


def forget_trash(db, value):
    return db.execute("DELETE FROM file_trash WHERE stored_path=?", (value,))


def file_by_id(db, file_id):
    return db.execute("SELECT * FROM plan_files WHERE id=?", (file_id,)).fetchone()


def insert_file(db, params):
    return db.execute("INSERT INTO plan_files VALUES(?,?,?,?,?)", params)


def all_files(db):
    return db.execute("SELECT * FROM plan_files")


def save_preference(db, params):
    return db.execute(
        "INSERT INTO plan_preferences VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json",
        params,
    )


def preference(db, key):
    return db.execute("SELECT value_json FROM plan_preferences WHERE key=?", (key,)).fetchone()


def update_metadata(db, params):
    return db.execute("UPDATE plans SET metadata_json=?,revision=revision+1 WHERE id=?", params)


def delete_file(db, file_id):
    return db.execute("DELETE FROM plan_files WHERE id=?", (file_id,))
