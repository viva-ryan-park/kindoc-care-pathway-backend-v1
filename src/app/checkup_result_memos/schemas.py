from pydantic import Field

from app.core.constants import MAX_PAGE_SIZE
from app.core.pagination import PageQuery
from app.core.responses import PageData
from app.core.schemas import KstDatetime, RequestSchema, Schema
from app.enums.checkup_results import MemoWriterType

# 기존 화면이 한 번에 읽는 개수
MEMO_PAGE_SIZE = 10


class MemoListQuery(PageQuery):
    size: int = Field(
        default=MEMO_PAGE_SIZE,
        ge=1,
        le=MAX_PAGE_SIZE,
        description=f"한 페이지 항목 수 (기본 {MEMO_PAGE_SIZE}, 최대 {MAX_PAGE_SIZE})",
    )
    writer: MemoWriterType = Field(
        description="볼 메모의 작성 구분. 병원 담당자는 무엇을 보내도 HOSPITAL 만 본다"
    )


class MemoCreateRequest(RequestSchema):
    memo: str = Field(description="메모 내용")


class MemoAuthor(Schema):
    id: int = Field(description="계정 번호")
    name: str = Field(description="이름")
    email: str = Field(description="이메일")
    role: MemoWriterType = Field(description="쓴 쪽. 관리자 ADMIN, 병원 HOSPITAL")


class MemoItem(Schema):
    id: int = Field(description="메모 번호")
    memo: str | None = Field(description="메모 내용")
    created_at: KstDatetime = Field(description="쓴 시각")
    updated_at: KstDatetime = Field(description="고친 시각. 고치는 API 가 없어 쓴 시각과 같다")
    author: MemoAuthor = Field(description="쓴 사람")


class MemoListResponse(Schema):
    items: list[MemoItem] = Field(description="메모. 최신순")
    page_data: PageData = Field(description="페이지 정보")
