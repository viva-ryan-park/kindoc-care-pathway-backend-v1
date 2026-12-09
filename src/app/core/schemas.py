"""모든 API 스키마의 베이스와 공통 필드 타입 (규약 §8)."""

from datetime import UTC, datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, PlainSerializer

from app.lib.timezones import KST, to_kst


class Schema(BaseModel):
    """응답·내부 스키마의 베이스. ORM 모델에서 바로 만들 수 있다 (`model_validate(model)`)."""

    model_config = ConfigDict(from_attributes=True)


class RequestSchema(Schema):
    """요청 본문 스키마의 베이스. 정의하지 않은 필드가 오면 400 으로 거절한다."""

    model_config = ConfigDict(extra="forbid")


def _to_utc(value: datetime) -> datetime:
    """요청의 시각을 UTC 로 바꾼다. 오프셋이 없으면 KST 로 본다."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=KST)
    return value.astimezone(UTC)


def _to_kst_iso(value: datetime) -> str:
    """응답의 시각을 KST ISO 8601 + 오프셋, 초 단위로 바꾼다: 2026-10-27T15:00:00+09:00"""
    return to_kst(value).isoformat(timespec="seconds")


KstDatetime = Annotated[
    datetime,
    AfterValidator(_to_utc),
    PlainSerializer(_to_kst_iso, return_type=str, when_used="json"),
]
"""스키마의 시각 필드 타입. 안에서는 UTC, JSON 으로 나갈 때만 KST (규약 §9.1)."""
