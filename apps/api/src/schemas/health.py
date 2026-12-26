from pydantic import Field

from src.schemas.common import ApiModel


class AlarmIn(ApiModel):
    """A rehearsal that rang (`jobs.sleep`), as the web service hands it back."""

    mark: str = Field(max_length=200)
