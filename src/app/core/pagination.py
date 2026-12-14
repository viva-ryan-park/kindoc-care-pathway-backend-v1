"""페이지 나누기 (규약 §4). fastapi-pagination 을 감싸 팀 목록 응답 모양으로 바꾼다.

- schemas: 목록 쿼리 스키마는 `PageQuery` 를 상속한다.
  ?page=1&size=20 과 검색 조건을 한 스키마로 받는다.
- router: `query: Annotated[XxxListQuery, Query()]` 로 받는다. 모르는 쿼리 이름이 오면 400 이다.
- repository: `paginate(queryset, page_query)` 로 한 페이지를 조회한다.
- service: `to_page_response(page, XxxResponse.model_validate)` 로 응답 스키마 목록으로 바꾼다.
  응답 칸 이름이 모델과 다르면 한 건을 바꾸는 함수를 넘긴다 (`_to_list_item` 등).
"""

from collections.abc import Callable
from typing import cast

from fastapi_pagination import Page, Params
from fastapi_pagination.ext.tortoise import apaginate
from pydantic import BaseModel, Field
from tortoise.models import Model
from tortoise.queryset import QuerySet

from app.core.constants import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE
from app.core.responses import PageData, PageResponse
from app.core.schemas import RequestSchema


class PageQuery(RequestSchema):
    """목록 쿼리 스키마의 베이스. 페이지 칸을 검색 조건과 같은 스키마에 둔다.

    따로 받으면 쿼리 스키마가 페이지 칸을 모르는 이름으로 보고 거절한다.
    """

    page: int = Field(default=1, ge=1, description="페이지 번호 (1부터)")
    size: int = Field(
        default=DEFAULT_PAGE_SIZE,
        ge=1,
        le=MAX_PAGE_SIZE,
        description=f"한 페이지 항목 수 (최대 {MAX_PAGE_SIZE})",
    )


async def paginate[M: Model](queryset: QuerySet[M], page_query: PageQuery) -> Page[M]:
    """쿼리에서 한 페이지를 조회한다. 전체 개수를 세는 쿼리가 한 번 더 나간다."""
    params = Params(page=page_query.page, size=page_query.size)
    return cast(Page[M], await apaginate(queryset, params))


def to_page_response[M: Model, T: BaseModel](
    page: Page[M], to_item: Callable[[M], T]
) -> PageResponse[T]:
    """모델 페이지를 응답 스키마 페이지로 바꾼다. 모델은 그대로 내보내지 않는다 (규약 §2).

    to_item 은 모델 한 건을 응답 스키마 한 건으로 바꾸는 함수다.
    응답 칸 이름이 모델과 같으면 `XxxResponse.model_validate` 를,
    다르면(기존 API 와 이름을 맞출 때 등) service 의 변환 함수를 넘긴다.
    """
    return PageResponse[T](
        items=[to_item(item) for item in page.items],
        page_data=PageData(page=page.page, pages=page.pages, size=page.size, total=page.total or 0),
    )
