from pydantic import Field

from src.schemas.common import ApiModel


class AlarmIn(ApiModel):
    mark: str = Field(max_length=200)
