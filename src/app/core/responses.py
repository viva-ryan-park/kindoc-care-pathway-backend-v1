"""팀 공통 응답 envelope `ApiResponse` (규약 §4, `[팀 계약]`).

envelope 의 키 중 `requestId`, `trackingId` 만 camelCase 이고, `data` 안은 snake_case 다.
"""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.core.config import get_settings
from app.core.context import get_request_id


class Meta(BaseModel):
    # JSON 키는 camelCase(alias), 파이썬에서는 snake_case 이름으로 쓴다.
    # mypy pydantic 플러그인이 읽을 수 있도록 클래스마다 직접 적는다.
    model_config = ConfigDict(validate_by_name=True, serialize_by_alias=True)

    request_id: str = Field(
        default="",
        alias="requestId",
        description="요청 ID (X-Request-ID 헤더와 같다)",
    )


class ErrorBody(BaseModel):
    # JSON 키는 camelCase(alias), 파이썬에서는 snake_case 이름으로 쓴다.
    # mypy pydantic 플러그인이 읽을 수 있도록 클래스마다 직접 적는다.
    model_config = ConfigDict(validate_by_name=True, serialize_by_alias=True)

    code: str = Field(description="에러 코드 (UPPER_SNAKE_CASE). 클라이언트는 이 값으로 분기한다")
    message: str = Field(description="사용자에게 그대로 보여 줄 수 있는 문장")
    tracking_id: str | None = Field(
        default=None,
        alias="trackingId",
        description="500 일 때 Sentry 이벤트 ID",
    )
    details: list[dict[str, Any]] | None = Field(default=None, description="필드별 검증 오류 등")


class ApiResponse[T](BaseModel):
    # JSON 키는 camelCase(alias), 파이썬에서는 snake_case 이름으로 쓴다.
    # mypy pydantic 플러그인이 읽을 수 있도록 클래스마다 직접 적는다.
    model_config = ConfigDict(validate_by_name=True, serialize_by_alias=True)

    version: str = Field(description="API 버전 (<서비스>Api/<메이저 버전>)")
    meta: Meta = Field(default_factory=Meta)
    success: bool
    data: T | None = None
    error: ErrorBody | None = None


class PageData(BaseModel):
    page: int = Field(description="현재 페이지 (1부터)")
    pages: int = Field(description="전체 페이지 수")
    size: int = Field(description="한 페이지 항목 수")
    total: int = Field(description="전체 항목 수")


class PageResponse[T](BaseModel):
    """목록 응답의 data 모양 `[팀 계약]`: {items, page_data}. core/pagination.py 가 만든다."""

    items: list[T] = Field(description="이번 페이지의 항목")
    page_data: PageData = Field(description="페이지 정보")


def ok[T](data: T) -> ApiResponse[T]:
    """성공 응답으로 감싼다. router 는 항상 이 함수로 반환한다."""
    return ApiResponse[T](
        version=get_settings().api_version,
        meta=Meta(request_id=get_request_id() or ""),
        success=True,
        data=data,
    )


def fail(error: ErrorBody, *, request_id: str) -> ApiResponse[None]:
    """실패 응답. 예외 핸들러만 쓴다 — router·service 는 예외를 던진다."""
    return ApiResponse[None](
        version=get_settings().api_version,
        meta=Meta(request_id=request_id),
        success=False,
        error=error,
    )
