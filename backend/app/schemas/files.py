from pydantic import BaseModel, Field


class NewFile(BaseModel):
    parent: str = Field(default="", max_length=1000)
    name: str = Field(min_length=1, max_length=200)
    kind: str = "markdown"


class MoveFile(BaseModel):
    source: str = Field(min_length=1, max_length=1000)
    destination: str = Field(min_length=1, max_length=1000)


class PathFile(BaseModel):
    path: str = Field(min_length=1, max_length=1000)
