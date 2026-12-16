from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Request, Response

from ...core.dependencies import COOKIE, current_user
from ...integrations.mailer import EmailSender
from ...schemas.auth import (
    Credentials,
    EmailRequest,
    PasswordReset,
    Registration,
    SettingsPatch,
    VerificationRequest,
)
from ...services.auth_service import AccountStore
from ...services.mail_service import AccountMail


def account_router(store: AccountStore, secure_cookies=False):
    router = APIRouter(prefix="/api/auth", tags=["accounts"])
    mail = AccountMail(store, EmailSender.from_env())

    def client_ip(request):
        return request.client.host if request.client else "unknown"

    @router.post("/email-code")
    def email_code(body: VerificationRequest, request: Request):
        mail.require_mailer()
        email, code = store.issue_code(body.email, body.purpose, client_ip(request), body.password)
        mail.deliver_code(email, body.purpose, code, report_failure=True)
        return {"accepted": True}

    @router.post("/register", status_code=201)
    def register(body: Registration, request: Request):
        return {
            "user": store.register(
                body.email, body.password, body.nickname, client_ip(request), code=body.code
            )
        }

    @router.post("/login")
    def login(body: Credentials, request: Request, response: Response):
        raw, lifetime = store.login(
            body.email,
            body.password,
            body.remember,
            client_ip(request),
            request.cookies.get(COOKIE),
            body.code,
        )
        response.set_cookie(
            COOKIE,
            raw,
            httponly=True,
            secure=secure_cookies,
            samesite="strict",
            max_age=lifetime if body.remember else None,
            path="/",
        )
        return {
            "user": store.current(raw),
            "csrf_token": store.csrf(raw),
            "settings": store.settings(store.current(raw)["id"]),
        }

    @router.get("/me")
    def current(request: Request):
        identity = store.current(request.cookies.get(COOKIE))
        if not identity:
            return {"user": None}
        return {
            "user": identity,
            "csrf_token": store.csrf(request.cookies[COOKIE]),
            "settings": store.settings(identity["id"]),
        }

    @router.post("/logout")
    def logout(request: Request, response: Response):
        raw = request.cookies.get(COOKIE)
        if store.current(raw):
            current_user(store, request, csrf=True)
        store.logout(raw)
        response.delete_cookie(COOKIE, path="/", secure=secure_cookies, httponly=True, samesite="strict")
        return {"signed_out": True}

    @router.get("/settings")
    def settings(request: Request):
        return store.settings(current_user(store, request)["id"])

    @router.patch("/settings")
    def save_settings(body: SettingsPatch, request: Request):
        return store.update_settings(
            current_user(store, request, csrf=True)["id"], body.model_dump(exclude_none=True)
        )

    @router.post("/password-reset")
    def password_reset(body: EmailRequest, request: Request, background: BackgroundTasks):
        mail.require_mailer()
        email, code = store.issue_code(body.email, "reset_password", client_ip(request))
        background.add_task(mail.deliver_code, email, "reset_password", code)
        return {"accepted": True}

    @router.post("/password-reset/confirm")
    def confirm_password_reset(body: PasswordReset, request: Request, background: BackgroundTasks):
        store.reset_password(body.email, body.code, body.password, client_ip(request))
        if mail.mailer is not None:
            background.add_task(mail.notify_reset, store.normalize_email(body.email))
        return {"password_reset": True}

    return router
