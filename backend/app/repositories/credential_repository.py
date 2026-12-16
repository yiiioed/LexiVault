"""SQLite operations for credential. Callers supply the active connection."""


def any_saved(db):
    return db.execute("SELECT 1 FROM openalex_credentials UNION ALL SELECT 1 FROM model_providers LIMIT 1").fetchone()


def configured(db, user_id):
    return db.execute("SELECT 1 FROM openalex_credentials WHERE user_id=?", (user_id,)).fetchone()


def read_key(db, user_id):
    return db.execute(
        "SELECT ciphertext FROM openalex_credentials WHERE user_id=?", (user_id,)
    ).fetchone()


def save_key(db, params):
    return db.execute(
        """INSERT INTO openalex_credentials(user_id,ciphertext) VALUES(?,?)
                          ON CONFLICT(user_id) DO UPDATE SET ciphertext=excluded.ciphertext""",
        params,
    )


def delete_key(db, user_id):
    return db.execute("DELETE FROM openalex_credentials WHERE user_id=?", (user_id,))
