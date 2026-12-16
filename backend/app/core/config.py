"""Package-relative paths and optional local settings. Process environment wins."""

import os
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PACKAGE_DIR = Path(__file__).resolve().parents[2]
PROJECT_DIR = PACKAGE_DIR.parent
PACKAGE_NAME = __package__.split(".")[0]


def default_data_dir():
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home() / ".local" / "share"))) / "LexiVault"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="LEXIVAULT_",
        env_file=PACKAGE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )
    smtp_host: str = ""
    smtp_user: str = ""
    smtp_from: str | None = None
    smtp_port: str | None = None
    smtp_security: str = "ssl"
    smtp_password: str = Field(default="", repr=False)
    credentials_key: str | None = Field(default=None, repr=False)
    email_code_secret: str | None = Field(default=None, repr=False)
