"""페이지 나누기 (규약 §4). fastapi-pagination 을 감싸 팀 목록 응답 모양으로 바꾼다.

- router: `params: Annotated[PageParams, Depends()]` 로 ?page=1&size=20 을 받는다.
- repository: `paginate(queryset, params)` 로 한 페이지를 조회한다.
- service: `to_page_response(page, XxxResponse)` 로 응답 스키마 목록으로 바꾼다.
"""

from typing import cast

from fastapi import Query
from fastapi_pagination import Page, Params
from fastapi_pagination.ext.tortoise import apaginate
from pydantic import BaseModel
from tortoise.models import Model
from tortoise.queryset import QuerySet

from app.core.constants import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE
from app.core.responses import PageData, PageResponse


class PageParams(Params):
    page: int = Query(1, ge=1, description="페이지 번호 (1부터)")
    size: int = Query(
        DEFAULT_PAGE_SIZE,
        ge=1,
        le=MAX_PAGE_SIZE,
        description=f"한 페이지 항목 수 (최대 {MAX_PAGE_SIZE})",
    )


async def paginate[M: Model](query: QuerySet[M], params: PageParams) -> Page[M]:
    """쿼리에서 한 페이지를 조회한다. 전체 개수를 세는 쿼리가 한 번 더 나간다."""
    return cast(Page[M], await apaginate(query, params))


def to_page_response[M: Model, T: BaseModel](
    page: Page[M], item_schema: type[T]
) -> PageResponse[T]:
    """모델 페이지를 응답 스키마 페이지로 바꾼다. 모델은 그대로 내보내지 않는다 (규약 §2)."""
    return PageResponse[T](
        items=[item_schema.model_validate(item) for item in page.items],
        page_data=PageData(page=page.page, pages=page.pages, size=page.size, total=page.total or 0),
    )
