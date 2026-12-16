from typing import Annotated, Literal

from pydantic import (
    AnyHttpUrl,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

Author = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Tag = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]


class SourceInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    provider: str = Field(min_length=1, max_length=80)
    external_id: str = Field(default="", max_length=400)
    url: AnyHttpUrl | Literal[""] = ""
    license_hint: str = Field(default="", max_length=500)


class DocumentInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=500)
    authors: list[Author] = Field(default_factory=list, max_length=100)
    year: int | None = Field(default=None, ge=1000, le=2200)
    abstract: str = Field(default="", max_length=50000)
    doi: str | None = Field(default=None, max_length=512)
    document_type: Literal["paper", "preprint", "report", "other"] = "paper"
    source: SourceInput | None = None


class MetadataPatch(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    expected_version: int = Field(ge=1)
    title: str | None = Field(default=None, min_length=1, max_length=500)
    authors: list[Author] | None = Field(default=None, max_length=100)
    year: int | None = Field(default=None, ge=1000, le=2200)
    abstract: str | None = Field(default=None, max_length=50000)
    doi: str | None = Field(default=None, max_length=512)
    document_type: Literal["paper", "preprint", "report", "other"] | None = None
    reading_status: Literal["unread", "reading", "read"] | None = None

    @model_validator(mode="after")
    def required_values(self):
        for key in {
            "title",
            "authors",
            "abstract",
            "document_type",
            "reading_status",
        } & self.model_fields_set:
            if getattr(self, key) is None:
                raise ValueError(f"{key} 不能为 null")
        return self


class TagsInput(BaseModel):
    names: list[Tag] = Field(max_length=50)


class CollectionInput(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    parent_id: str | None = Field(default=None, max_length=100)


class AnnotationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision_id: str = Field(min_length=1, max_length=100)
    page: int = Field(ge=1)
    quote: str = Field(default="", max_length=30000)
    comment: str = Field(default="", max_length=10000)
    bbox: tuple[float, float, float, float] | None = None
