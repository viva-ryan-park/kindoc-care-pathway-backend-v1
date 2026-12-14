"""팀 공통 응답 envelope `ApiResponse` (규약 §4, `[팀 계약]`).

envelope 와 `data` 안의 JSON 키는 모두 camelCase 다 (`Schema` 를 상속한다).
"""

from typing import Any

from pydantic import Field

from app.core.config import get_settings
from app.core.context import get_request_id
from app.core.schemas import Schema


class Meta(Schema):
    request_id: str = Field(default="", description="요청 ID (X-Request-ID 헤더와 같다)")


class ErrorBody(Schema):
    code: str = Field(description="에러 코드 (UPPER_SNAKE_CASE). 클라이언트는 이 값으로 분기한다")
    message: str = Field(description="사용자에게 그대로 보여 줄 수 있는 문장")
    details: list[dict[str, Any]] | None = Field(default=None, description="필드별 검증 오류 등")


class ApiResponse[T](Schema):
    version: str = Field(description="API 버전 (<서비스>Api/<메이저 버전>)")
    meta: Meta = Field(default_factory=Meta)
    success: bool
    data: T | None = None
    error: ErrorBody | None = None


class PageData(Schema):
    page: int = Field(description="현재 페이지 (1부터)")
    pages: int = Field(description="전체 페이지 수")
    size: int = Field(description="한 페이지 항목 수")
    total: int = Field(description="전체 항목 수")


class PageResponse[T](Schema):
    """목록 응답의 data 모양: {items, pageData}. core/pagination.py 가 만든다."""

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
