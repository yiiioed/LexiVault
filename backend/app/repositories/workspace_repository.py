"""SQLite operations for workspace. Callers supply the active connection."""


def identity(db):
    return db.execute("SELECT value FROM meta WHERE key='identity'").fetchone()


def name(db):
    return db.execute("SELECT value FROM meta WHERE key='name'").fetchone()
