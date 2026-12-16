from pydantic import BaseModel, Field


class NoteInput(BaseModel):
    markdown: str = Field(max_length=2 * 1024 * 1024)
    expected_revision: str = Field(max_length=80)
    path: str | None = Field(default=None, max_length=1000)


class PositionInput(BaseModel):
    page: int = Field(ge=1)
