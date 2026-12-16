from pydantic import BaseModel, Field


class Entry(BaseModel):
    plan: dict
    expected_revision: int = Field(ge=0)
    markdown: str = Field(max_length=8 * 1024 * 1024)


class Manifest(BaseModel):
    plans: list[Entry] = Field(min_length=1, max_length=2000)
    files: list[dict] = Field(default_factory=list, max_length=2048)


class Preference(BaseModel):
    value: object = None


class AttachmentRemoval(BaseModel):
    expected_revision: int = Field(ge=1)
