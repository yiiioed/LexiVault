from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
)

EmailCode = Annotated[str, Field(min_length=4, max_length=4, pattern=r"^[0-9]{4}$")]


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=1, max_length=254)
    password: str = Field(min_length=1, max_length=128)
    remember: bool = False
    code: EmailCode | None = None


class Registration(Credentials):
    nickname: str = Field(default="", max_length=80)
    code: EmailCode


class EmailRequest(BaseModel):
    email: str = Field(min_length=1, max_length=254)


class VerificationRequest(EmailRequest):
    purpose: Literal["register", "verify_email"]
    password: str | None = Field(default=None, max_length=128)


class PasswordReset(EmailRequest):
    code: EmailCode
    password: str = Field(min_length=1, max_length=128)


class SettingsPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    theme: Literal["light", "dark"] | None = None
    font_size: int | None = Field(default=None, ge=12, le=26)
