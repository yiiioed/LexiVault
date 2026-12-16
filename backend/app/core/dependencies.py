import secrets

from ..core.exceptions import StoreError

COOKIE = "lv_account_session"


def current_user(store, request, csrf=False):
    raw = request.cookies.get(COOKIE)
    identity = store.current(raw)
    if not identity:
        raise StoreError("请先登录账号。", 401, code="loginRequired")
    if csrf and not secrets.compare_digest(request.headers.get("x-account-csrf", ""), store.csrf(raw)):
        raise StoreError("账号请求校验失败，请刷新页面。", 403)
    return identity
