"""Dispatch account mail without leaking credentials or verification codes into logs."""

import logging
import smtplib

from ..core.exceptions import StoreError

logger = logging.getLogger(__name__)


class AccountMail:
    def __init__(self, store, mailer):
        self.store = store
        self.mailer = mailer

    def require_mailer(self):
        if self.mailer is None:
            raise StoreError("邮件服务尚未配置。", 503, code="mailUnavailable")

    def deliver_code(self, email, purpose, code, report_failure=False):
        if code is None:
            return
        try:
            self.mailer.send_code(email, purpose, code)
        except (OSError, ValueError, smtplib.SMTPException):
            self.store.discard_code(email, purpose, code)
            logger.warning("Account email delivery failed for %s", purpose)
            if report_failure:
                raise StoreError("验证码邮件发送失败，请稍后重试。", 503, code="mailDeliveryFailed")

    def notify_reset(self, email):
        try:
            self.mailer.notify_password_reset(email)
        except (OSError, ValueError, smtplib.SMTPException):
            logger.warning("Password reset notification delivery failed")
