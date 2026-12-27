from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Acquisition(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    id: str = Field(min_length=1, max_length=512)
    directory: str = Field(default="", max_length=1000)
    separate_version: bool = False


Provider = Literal["arxiv", "openalex", "crossref", "europepmc"]
