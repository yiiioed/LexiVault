from pydantic import BaseModel, Field


class WorkspaceInput(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class AssistantInput(BaseModel):
    expected_version: int = Field(ge=0)
    state: dict
