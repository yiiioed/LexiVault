"""Account identities are separate from portable local research workspaces."""

from __future__ import annotations

from ..core.exceptions import StoreError
from ..db.database import backup, connect, tables

ACCOUNT_VERSION = 4


def migrate_accounts(path):
    with connect(path) as db:
        if tables(db):
            if "account_meta" not in tables(db):
                raise StoreError("账号目录中存在其他数据库。")
            version = db.execute("SELECT value FROM account_meta WHERE key='schema_version'").fetchone()
            if version and int(version[0]) > ACCOUNT_VERSION:
                raise StoreError("账号数据库来自更新版本，请升级程序。")
            if version and int(version[0]) < ACCOUNT_VERSION:
                backup(path, f"v{version[0]}")
        db.executescript("""
            CREATE TABLE IF NOT EXISTS account_meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS users(
                id TEXT PRIMARY KEY,email TEXT NOT NULL UNIQUE,nickname TEXT NOT NULL,
                password_hash TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','disabled')),
                created_at REAL NOT NULL,updated_at REAL NOT NULL,last_login_at REAL);
            CREATE TABLE IF NOT EXISTS sessions(
                id TEXT PRIMARY KEY,user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                token_hash TEXT NOT NULL UNIQUE,created_at REAL NOT NULL,expires_at REAL NOT NULL,
                remembered INTEGER NOT NULL DEFAULT 0,revoked_at REAL);
            CREATE INDEX IF NOT EXISTS sessions_user ON sessions(user_id);
            CREATE INDEX IF NOT EXISTS sessions_expiry ON sessions(expires_at);
            CREATE TABLE IF NOT EXISTS user_settings(
                user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                settings_json TEXT NOT NULL DEFAULT '{}',updated_at REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS account_tokens(
                id TEXT PRIMARY KEY,user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                purpose TEXT NOT NULL CHECK(purpose IN ('verify_email','reset_password')),
                token_hash TEXT NOT NULL UNIQUE,expires_at REAL NOT NULL,used_at REAL);
            CREATE TABLE IF NOT EXISTS auth_attempts(key_hash TEXT NOT NULL,created_at REAL NOT NULL);
            CREATE INDEX IF NOT EXISTS auth_attempts_key ON auth_attempts(key_hash,created_at);
            CREATE TABLE IF NOT EXISTS email_challenges(
                email TEXT NOT NULL, purpose TEXT NOT NULL, digest TEXT NOT NULL,
                sent_at REAL NOT NULL, expires_at REAL NOT NULL,
                PRIMARY KEY(email,purpose));
        """)
        version = db.execute("SELECT value FROM account_meta WHERE key='schema_version'").fetchone()
        if version and int(version[0]) > ACCOUNT_VERSION:
            raise StoreError("账号数据库来自更新版本，请升级程序。")
        db.execute("BEGIN IMMEDIATE")
        if "email_verified_at" not in {row["name"] for row in db.execute("PRAGMA table_info(users)")}:
            db.execute("ALTER TABLE users ADD COLUMN email_verified_at REAL")
        db.execute("""CREATE TABLE IF NOT EXISTS openalex_credentials(
            user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            ciphertext BLOB NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS model_providers(
            id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            name TEXT NOT NULL, base_url TEXT NOT NULL, ciphertext BLOB NOT NULL,
            enabled INTEGER NOT NULL, version INTEGER NOT NULL DEFAULT 1,
            UNIQUE(user_id, name COLLATE NOCASE))""")
        db.execute("""CREATE TABLE IF NOT EXISTS provider_models(
            id TEXT PRIMARY KEY, provider_id TEXT NOT NULL REFERENCES model_providers(id) ON DELETE CASCADE,
            model_id TEXT NOT NULL, enabled INTEGER NOT NULL, selected INTEGER NOT NULL DEFAULT 0,
            UNIQUE(provider_id, model_id))""")
        db.execute(
            "INSERT OR REPLACE INTO account_meta VALUES('schema_version',?)", (str(ACCOUNT_VERSION),)
        )
