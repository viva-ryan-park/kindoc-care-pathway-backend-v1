from dataclasses import dataclass
from datetime import date, datetime
from typing import Annotated, Self

from pydantic import Field, StringConstraints, model_validator

from app.core.constants import MAX_PAGE_SIZE
from app.core.pagination import PageQuery
from app.core.responses import PageData
from app.core.schemas import KstDatetime, Schema
from app.enums.checkup_results import (
    CheckupResultDateType,
    CheckupType,
    ReservationType,
    SummaryState,
)

# DB 칸 길이와 같다 (수검자 이름, 센터 병원코드).
_TARGET_NAME_MAX_LENGTH = 50
_CENTER_CODE_MAX_LENGTH = 50
# 기존 종합소견 목록과 같은 한 페이지 항목 수. 공통 기본값(20)과 다르다.
_LIST_PAGE_SIZE = 50

_CenterCode = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=_CENTER_CODE_MAX_LENGTH)
]


class CheckupResultListQuery(PageQuery):
    """종합소견 목록 검색 조건과 페이지 (쿼리 파라미터). 모두 선택."""

    size: int = Field(
        default=_LIST_PAGE_SIZE,
        ge=1,
        le=MAX_PAGE_SIZE,
        description=f"한 페이지 항목 수 (기본 {_LIST_PAGE_SIZE}, 최대 {MAX_PAGE_SIZE})",
    )
    date_type: CheckupResultDateType = Field(
        default=CheckupResultDateType.CREATED,
        description="기간 기준. CREATED 등록(수정)일시, DONE_AT 검진일",
    )
    start_date: date | None = Field(default=None, description="기간 시작일. 없으면 종료일 90일 전")
    end_date: date | None = Field(default=None, description="기간 종료일 (그날 포함). 없으면 오늘")
    search: str | None = Field(
        default=None,
        max_length=_TARGET_NAME_MAX_LENGTH,
        description="이름 또는 생년월일(예: 1980-01)에 이 글자가 들어간 결과만",
    )
    summary_state: SummaryState | None = Field(default=None, description="이 종합소견 상태만")
    checkup_type: CheckupType | None = Field(default=None, description="이 검진 타입만")
    resv_type: ReservationType | None = Field(default=None, description="이 예약 방식만")
    center_codes: list[_CenterCode] | None = Field(
        default=None, description="이 병원코드들의 센터만. 병원 담당자는 범위 안에서만 본다"
    )

    @model_validator(mode="after")
    def _check_period(self) -> Self:
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("시작일은 종료일보다 늦을 수 없습니다.")
        return self


class CheckupResultListItem(Schema):
    """종합소견 목록의 한 줄. 이름·생년월일 가리기는 화면이 한다 (기존과 같음)."""

    id: int = Field(description="검진 결과 번호")
    resv_type: ReservationType = Field(description="예약 방식")
    checkup_type: CheckupType = Field(description="검진 타입")
    center_code: str = Field(description="병원코드")
    center_name: str = Field(description="병원명")
    target_name: str = Field(description="수검자 이름")
    target_birthday: date | None = Field(description="수검자 생년월일")
    target_gender: int | None = Field(description="수검자 성별. 1 남, 2 여")
    checkup_date: date = Field(description="검진일 (KST)")
    is_third_party: bool = Field(description="정보제공동의")
    summary_state: SummaryState = Field(description="종합소견 상태")
    edited_at: KstDatetime = Field(
        description="등록(수정)일시. 소견 수정 시각, 없으면 처음 만든 시각"
    )
    account_name: str | None = Field(description="최근 작성자 이름. 계정이 지워졌으면 null")


class CheckupResultListResponse(Schema):
    """종합소견 목록. 상태별 건수는 상태 필터를 뺀 같은 조건으로 센다 (기존과 같음)."""

    items: list[CheckupResultListItem] = Field(description="이번 페이지의 항목")
    page_data: PageData = Field(description="페이지 정보. total 은 상태 필터까지 건 건수")
    summary_state_counts: dict[SummaryState, int] = Field(description="종합소견 상태별 건수")


@dataclass(frozen=True)
class CheckupResultListFilter:
    """service → repository 전달용. 상태는 목록에만 걸고 건수에는 걸지 않아 따로 넘긴다."""

    date_type: CheckupResultDateType
    # UTC [시작, 끝)
    start_at: datetime
    end_at: datetime
    search: str | None
    checkup_type: CheckupType | None
    resv_type: ReservationType | None
    center_codes: list[str] | None
    # None 이면 모든 센터 (관리자)
    center_ids: list[int] | None
