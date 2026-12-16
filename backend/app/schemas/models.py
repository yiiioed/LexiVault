from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, SecretStr, field_validator

from ..core.exceptions import StoreError
from ..integrations.public_pdf import https_url


class Connection(BaseModel):
    provider_id: str | None = Field(default=None, max_length=64)
    base_url: str = Field(min_length=1, max_length=512)
    api_key: SecretStr | None = None

    @field_validator("base_url")
    @classmethod
    def validate_url(cls, value):
        value = value.strip().rstrip("/")
        url = https_url(value)
        if not url or url.query or url.fragment or "\\" in value or not value.isascii():
            raise StoreError("请填写公开的 HTTPS API 地址，不含账号、查询参数或片段。", 422)
        if urlsplit(value).path.endswith(("/chat/completions", "/models")):
            raise StoreError("请填写 API 根地址，去掉 /models 或 /chat/completions。", 422)
        return value

    @field_validator("api_key")
    @classmethod
    def validate_key(cls, value):
        if value is not None:
            key = value.get_secret_value()
            if not 1 <= len(key) <= 2048 or not key.isascii() or not key.isprintable() or " " in key:
                raise StoreError("API Key 格式无效，请检查空格和换行。", 422)
        return value


class ModelOption(BaseModel):
    model_id: str = Field(min_length=1, max_length=160, pattern=r"^\S+$")
    enabled: bool = True


class ProviderInput(Connection):
    name: str = Field(min_length=1, max_length=60)
    enabled: bool = True
    version: int | None = None
    models: list[ModelOption] = Field(max_length=1000)


class Selection(BaseModel):
    id: str = Field(min_length=1, max_length=64)


class Turn(BaseModel):
    role: Literal["user", "assistant"]
    text: str = Field(min_length=1, max_length=50000)


class ChatInput(Selection):
    messages: list[Turn] = Field(min_length=1, max_length=150)
