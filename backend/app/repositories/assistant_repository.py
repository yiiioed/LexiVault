"""SQLite operations for assistant. Callers supply the active connection."""


def state(db):
    return db.execute("SELECT version,state_json FROM assistant_state WHERE id=1").fetchone()


def conversations(db):
    return db.execute("SELECT * FROM conversations ORDER BY position")


def messages(db, value):
    return db.execute("SELECT * FROM messages WHERE conversation_id=? ORDER BY position", (value,))


def version(db):
    return db.execute("SELECT version FROM assistant_state WHERE id=1").fetchone()


def clear_conversations(db):
    return db.execute("DELETE FROM conversations")


def insert_conversation(db, params):
    return db.execute("INSERT INTO conversations VALUES(?,?,?,?,?,?)", params)


def insert_message(db, params):
    return db.execute("INSERT INTO messages VALUES(?,?,?,?,?,?,?)", params)


def save_state(db, params):
    return db.execute(
        "INSERT INTO assistant_state VALUES(1,?,?) ON CONFLICT(id) DO UPDATE SET version=excluded.version,state_json=excluded.state_json",
        params,
    )
