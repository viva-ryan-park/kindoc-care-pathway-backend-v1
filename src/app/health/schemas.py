from typing import Literal

from pydantic import Field

from app.core.schemas import Schema


class HealthResponse(Schema):
    status: Literal["ok"] = Field(description="프로세스가 요청을 받을 수 있으면 ok")
