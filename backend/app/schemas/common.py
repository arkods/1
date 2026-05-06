from datetime import datetime

from pydantic import BaseModel, ConfigDict


class BaseSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ErrorResponse(BaseSchema):
    code: str
    message: str


class TimestampedResponse(BaseSchema):
    createdAt: datetime | None = None
    updatedAt: datetime | None = None
