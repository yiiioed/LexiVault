"""SQLite operations for auth. Callers supply the active connection."""


def expire_attempts(db, value):
    return db.execute("DELETE FROM auth_attempts WHERE created_at<?", (value,))


def count_attempts(db, params):
    return db.execute(
        "SELECT COUNT(*) FROM auth_attempts WHERE key_hash=? AND created_at>?", params
    ).fetchone()


def log_attempt(db, params):
    return db.execute("INSERT INTO auth_attempts VALUES(?,?)", params)


def by_email(db, email):
    return db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()


def challenge(db, params):
    return db.execute("SELECT * FROM email_challenges WHERE email=? AND purpose=?", params).fetchone()


def expire_challenges(db, now):
    return db.execute("DELETE FROM email_challenges WHERE expires_at<=?", (now,))


def save_challenge(db, params):
    return db.execute(
        """INSERT INTO email_challenges VALUES(?,?,?,?,?)
                ON CONFLICT(email,purpose) DO UPDATE SET digest=excluded.digest,
                sent_at=excluded.sent_at,expires_at=excluded.expires_at""",
        params,
    )


def discard_code(db, params):
    return db.execute("DELETE FROM email_challenges WHERE email=? AND purpose=? AND digest=?", params)


def code_digest(db, params):
    return db.execute(
        "SELECT digest,expires_at FROM email_challenges WHERE email=? AND purpose=?", params
    ).fetchone()


def consume_code(db, params):
    return db.execute("DELETE FROM email_challenges WHERE email=? AND purpose=?", params)


def email_exists(db, email):
    return db.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone()


def create_user(db, params):
    return db.execute(
        """INSERT INTO users(id,email,nickname,password_hash,created_at,updated_at,email_verified_at)
                    VALUES(?,?,?,?,?,?,?)""",
        params,
    )


def initialize_settings(db, params):
    return db.execute("INSERT INTO user_settings VALUES(?,'{}',?)", params)


def by_id(db, user_id):
    return db.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()


def verify_email(db, params):
    return db.execute("UPDATE users SET email_verified_at=? WHERE id=?", params)


def record_login(db, params):
    return db.execute(
        "UPDATE users SET password_hash=?,last_login_at=? WHERE id=? AND password_hash=? AND status='active'",
        params,
    ).rowcount


def active_user(db, email):
    return db.execute(
        """SELECT id FROM users WHERE email=? AND status='active'
                AND email_verified_at IS NOT NULL""",
        (email,),
    ).fetchone()


def set_password(db, params):
    return db.execute("UPDATE users SET password_hash=?,updated_at=? WHERE id=?", params)


def revoke_sessions(db, params):
    return db.execute("UPDATE sessions SET revoked_at=? WHERE user_id=? AND revoked_at IS NULL", params)


def create_session(db, params):
    return db.execute(
        "INSERT INTO sessions(id,user_id,token_hash,created_at,expires_at,remembered) VALUES(?,?,?,?,?,?)",
        params,
    )


def session_user(db, params):
    return db.execute(
        """SELECT u.* FROM users u JOIN sessions s ON s.user_id=u.id
                WHERE s.token_hash=? AND s.revoked_at IS NULL AND s.expires_at>? AND u.status='active'
                AND u.email_verified_at IS NOT NULL""",
        params,
    ).fetchone()


def revoke_session(db, params):
    return db.execute("UPDATE sessions SET revoked_at=? WHERE token_hash=?", params)


def settings(db, user_id):
    return db.execute("SELECT settings_json FROM user_settings WHERE user_id=?", (user_id,)).fetchone()


def save_settings(db, params):
    return db.execute(
        "INSERT INTO user_settings VALUES(?,?,?) ON CONFLICT(user_id) DO UPDATE SET settings_json=excluded.settings_json,updated_at=excluded.updated_at",
        params,
    )
