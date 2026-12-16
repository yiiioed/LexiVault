"""Account identities are separate from portable local research workspaces."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import time
import uuid
from pathlib import Path

from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from ..core.config import Settings
from ..core.exceptions import StoreError
from ..core.security import password_hasher
from ..db.account_migrations import migrate_accounts
from ..db.database import begin_write, connect
from ..repositories import auth_repository as repo


class AccountStore:
    def __init__(self, path: Path, clock=time.time):
        self.path, self.clock = path, clock
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_symlink():
            raise StoreError("账号数据库不能是符号链接。")
        self.passwords = password_hasher()
        self.dummy_hash = self.passwords.hash(secrets.token_urlsafe(24))
        secret = Settings().email_code_secret
        self.code_secret = secret.encode() if secret else secrets.token_bytes(32)
        migrate_accounts(path)

    @staticmethod
    def normalize_email(email):
        email = email.strip()
        try:
            local, domain = email.rsplit("@", 1)
            domain = domain.encode("idna").decode("ascii").lower()
        except (ValueError, UnicodeError):
            raise StoreError("请输入有效邮箱。", 422, code="invalidEmail")
        if (
            len(email) > 254
            or not 1 <= len(local) <= 64
            or local.startswith(".")
            or local.endswith(".")
            or ".." in local
            or re.search(r'[\s@<>(),:;"\\\[\]]', local)
            or "." not in domain
            or any(
                not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                for label in domain.split(".")
            )
        ):
            raise StoreError("请输入有效邮箱。", 422, code="invalidEmail")
        return local.casefold() + "@" + domain

    @staticmethod
    def validate_password(password):
        if (
            not 8 <= len(password) <= 128
            or not any(c.isalpha() for c in password)
            or not any(c.isdigit() for c in password)
        ):
            raise StoreError("密码需为 8–128 个字符，并包含字母与数字。", 422, code="invalidPassword")

    def rate_limit(self, kind, identity, limit=10, window=300):
        key = hashlib.sha256(f"{kind}\0{identity}".encode()).hexdigest()
        now = self.clock()
        with connect(self.path) as db:
            begin_write(db)
            repo.expire_attempts(db, now - 3600)
            count = repo.count_attempts(db, (key, now - window))[0]
            if count >= limit:
                raise StoreError(
                    "操作过于频繁，请稍后重试。", 429, code="rateLimited", retry_after=window
                )
            repo.log_attempt(db, (key, now))

    @staticmethod
    def public(user):
        return {key: user[key] for key in ("id", "email", "nickname", "created_at")}

    def _code_digest(self, email, purpose, code):
        return hmac.new(
            self.code_secret, f"{email}\0{purpose}\0{code}".encode(), hashlib.sha256
        ).hexdigest()

    def issue_code(self, email, purpose, ip="local", password=None):
        email = self.normalize_email(email)
        self.rate_limit("mail-ip", ip, limit=30, window=600)
        self.rate_limit("mail-email", email, limit=8, window=600)
        with connect(self.path) as db:
            user = repo.by_email(db, email)
        if purpose == "register" and user:
            raise StoreError("该邮箱已注册，请直接登录。", 409, code="emailExists")
        if purpose == "verify_email":
            user = self._check_credentials(email, password or "", ip)
            if user["email_verified_at"] is not None:
                raise StoreError("该邮箱已验证，请登录。", 409, code="emailAlreadyVerified")
        deliver = purpose != "reset_password" or bool(
            user and user["status"] == "active" and user["email_verified_at"] is not None
        )
        with connect(self.path) as db:
            begin_write(db)
            now = self.clock()
            previous = repo.challenge(db, (email, purpose))
            if previous and now < previous["sent_at"] + 60:
                if purpose == "reset_password":
                    return email, None
                raise StoreError(
                    "验证码已发送，请稍后再重发。",
                    429,
                    code="codeCooldown",
                    retry_after=max(1, int(previous["sent_at"] + 61 - now)),
                )
            repo.expire_challenges(db, now)
            while True:
                code = f"{secrets.randbelow(10000):04d}"
                digest = self._code_digest(email, purpose, code)
                if not previous or digest != previous["digest"]:
                    break
            repo.save_challenge(db, (email, purpose, digest, now, now + 600))
        return email, code if deliver else None

    def discard_code(self, email, purpose, code):
        with connect(self.path) as db:
            repo.discard_code(db, (email, purpose, self._code_digest(email, purpose, code)))

    def _limit_code_checks(self, email, ip):
        self.rate_limit("code-check-ip", ip, limit=80, window=600)
        self.rate_limit("code-check-email", email, limit=12, window=600)

    def _consume_code(self, db, email, purpose, code):
        row = repo.code_digest(db, (email, purpose))
        if not row or not hmac.compare_digest(
            row["digest"], self._code_digest(email, purpose, code or "")
        ):
            raise StoreError("验证码错误，请重新输入。", 422, code="invalidCode")
        if row["expires_at"] <= self.clock():
            raise StoreError("验证码已过期，请重新获取。", 422, code="expiredCode")
        repo.consume_code(db, (email, purpose))

    def register(self, email, password, nickname="", ip="local", code=None):
        email = self.normalize_email(email)
        self.validate_password(password)
        self._limit_code_checks(email, ip)
        hashed, now, identity = self.passwords.hash(password), self.clock(), uuid.uuid4().hex
        try:
            with connect(self.path) as db:
                begin_write(db)
                if repo.email_exists(db, email):
                    raise StoreError("该邮箱已注册，请直接登录。", 409, code="emailExists")
                self._consume_code(db, email, "register", code)
                repo.create_user(
                    db,
                    (
                        identity,
                        email,
                        (nickname.strip() or email.split("@")[0])[:80],
                        hashed,
                        now,
                        now,
                        now,
                    ),
                )
                repo.initialize_settings(db, (identity, now))
        except sqlite3.IntegrityError:
            raise StoreError("该邮箱已注册，请直接登录。", 409, code="emailExists")
        return self.public(self.user(identity))

    def user(self, user_id):
        with connect(self.path) as db:
            return repo.by_id(db, user_id)

    def _check_credentials(self, email, password, ip):
        self.rate_limit("login-ip", ip, limit=60)
        try:
            email = self.normalize_email(email)
        except StoreError:
            email = "<invalid>"
        self.rate_limit("login-email", email)
        with connect(self.path) as db:
            user = repo.by_email(db, email)
        try:
            self.passwords.verify(user["password_hash"] if user else self.dummy_hash, password)
            okay = user and user["status"] == "active"
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            okay = False
        if not okay:
            raise StoreError("邮箱或密码不正确。", 401, code="invalidCredentials")
        return user

    def login(self, email, password, remember=False, ip="local", old_token=None, code=None):
        user = self._check_credentials(email, password, ip)
        if user["email_verified_at"] is None:
            if code is None:
                raise StoreError("请先验证邮箱。", 403, code="emailVerificationRequired")
            self._limit_code_checks(user["email"], ip)
        new_hash = (
            self.passwords.hash(password)
            if self.passwords.check_needs_rehash(user["password_hash"])
            else user["password_hash"]
        )
        with connect(self.path) as db:
            # Recheck the hash so a concurrent password change cannot issue an old-password session.
            begin_write(db)
            if user["email_verified_at"] is None:
                self._consume_code(db, user["email"], "verify_email", code)
                repo.verify_email(db, (self.clock(), user["id"]))
            changed = repo.record_login(db, (new_hash, self.clock(), user["id"], user["password_hash"]))
            if not changed:
                raise StoreError("账号状态已变化，请重新登录。", 401, code="invalidCredentials")
            self._revoke(db, old_token)
            return self._new_session(db, user["id"], remember)

    def reset_password(self, email, code, password, ip="local"):
        email = self.normalize_email(email)
        self.validate_password(password)
        self._limit_code_checks(email, ip)
        hashed = self.passwords.hash(password)
        with connect(self.path) as db:
            begin_write(db)
            self._consume_code(db, email, "reset_password", code)
            user = repo.active_user(db, email)
            if not user:
                raise StoreError("验证码错误，请重新输入。", 422, code="invalidCode")
            now = self.clock()
            repo.set_password(db, (hashed, now, user["id"]))
            repo.revoke_sessions(db, (now, user["id"]))

    def _new_session(self, db, user_id, remember):
        raw, now = secrets.token_urlsafe(32), self.clock()
        lifetime = 30 * 86400 if remember else 12 * 3600
        repo.create_session(
            db,
            (
                uuid.uuid4().hex,
                user_id,
                hashlib.sha256(raw.encode()).hexdigest(),
                now,
                now + lifetime,
                int(remember),
            ),
        )
        return raw, lifetime

    @staticmethod
    def csrf(raw):
        return hmac.new(raw.encode(), b"lexivault-account-csrf-v1", hashlib.sha256).hexdigest()

    def current(self, raw):
        if not raw or len(raw) > 256:
            return None
        with connect(self.path) as db:
            row = repo.session_user(db, (hashlib.sha256(raw.encode()).hexdigest(), self.clock()))
        return self.public(row) if row else None

    def _revoke(self, db, raw):
        if raw:
            repo.revoke_session(db, (self.clock(), hashlib.sha256(raw.encode()).hexdigest()))

    def logout(self, raw):
        with connect(self.path) as db:
            self._revoke(db, raw)

    def settings(self, user_id):
        with connect(self.path) as db:
            row = repo.settings(db, user_id)
        return {"theme": "light", "font_size": 14} | (json.loads(row[0]) if row else {})

    def update_settings(self, user_id, settings):
        with connect(self.path) as db:
            begin_write(db)
            row = repo.settings(db, user_id)
            merged = (json.loads(row[0]) if row else {}) | settings
            repo.save_settings(db, (user_id, json.dumps(merged), self.clock()))
        return self.settings(user_id)
