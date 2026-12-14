"""모든 API 스키마의 베이스와 공통 필드 타입 (규약 §8)."""

from datetime import UTC, datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, PlainSerializer
from pydantic.alias_generators import to_camel

from app.lib.timezones import KST, to_kst


class Schema(BaseModel):
    """모든 API 스키마의 베이스. ORM 모델에서 바로 만들 수 있다 (`model_validate(model)`).

    파이썬 안에서는 snake_case 이름을 쓰고,
    JSON 키(응답·요청 본문·쿼리 파라미터)와 문서는 camelCase 다 (규약 §4).
    """

    # mypy pydantic 플러그인이 읽을 수 있도록 클래스마다 직접 적는다.
    model_config = ConfigDict(
        from_attributes=True,
        alias_generator=to_camel,
        validate_by_name=True,
        serialize_by_alias=True,
    )


class RequestSchema(Schema):
    """요청 본문·쿼리 파라미터 스키마의 베이스. camelCase 이름만 받는다.

    snake_case 이름이나 정의하지 않은 이름이 오면 400 으로 거절한다.
    코드 안에서 만들 때는 `model_validate({...}, by_name=True)` 로 snake_case 이름을 넘긴다.
    """

    model_config = ConfigDict(extra="forbid", validate_by_name=False)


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
