from dataclasses import dataclass
from datetime import date, datetime
from typing import Annotated, NamedTuple, Self

from pydantic import Field, StringConstraints, model_validator

from app.core.constants import MAX_PAGE_SIZE
from app.core.pagination import PageQuery
from app.core.responses import PageData
from app.core.schemas import KstDatetime, Schema
from app.enums.checkup_results import (
    EVALUATION_TAB_CHIPS,
    CheckupType,
    EvaluationItemSendStatus,
    EvaluationLevel,
    EvaluationListChip,
    EvaluationListDateType,
    EvaluationListTab,
    EvaluationPatientState,
    EvaluationReviewStatus,
    EvaluationState,
    ReservationType,
)

# DB 컬럼 길이와 같다 (수검자 이름, 센터 병원코드, 소분류의 유소견 묶음).
_TARGET_NAME_MAX_LENGTH = 50
_CENTER_CODE_MAX_LENGTH = 50
_CATEGORY_MAX_LENGTH = 255
# 유소견 현황 목록 한 페이지 항목 수. 공통 기본값(20)과 다르다.
_LIST_PAGE_SIZE = 50

_CenterCode = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=_CENTER_CODE_MAX_LENGTH)
]
_CategoryName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=_CATEGORY_MAX_LENGTH)
]


class EvaluationListQuery(PageQuery):
    """유소견 현황 목록 검색 조건 (쿼리 파라미터). 모두 선택. 검진 타입은 고정하지 않는다."""

    tab: EvaluationListTab = Field(
        default=EvaluationListTab.ALL,
        description="탭. ALL 전체, CLASSIFY 분류, REVIEW 검토, SEND 발송",
    )
    chip: EvaluationListChip | None = Field(
        default=None,
        description="필터 칩. 탭에 있는 칩만 받는다. "
        "CLASSIFY 는 REGISTERED·CLASSIFYING·CLASSIFY_FAILED, REVIEW 는 REVIEW_REQUIRED·REVIEWED, "
        "SEND 는 UNSCHEDULED·SCHEDULED·SENT·FAILED·CANCELED, ALL 은 모두",
    )
    categories: list[_CategoryName] | None = Field(
        default=None,
        description="유소견 카테고리 이름. 이 카테고리에 정상이 아닌 판정이 있고 "
        "그 검사가 탭과 칩에 맞는 결과만",
    )
    search: str | None = Field(
        default=None,
        max_length=_TARGET_NAME_MAX_LENGTH,
        description="이름 또는 생년월일(예: 1980-01)에 이 글자가 들어간 결과만",
    )
    date_type: EvaluationListDateType = Field(
        default=EvaluationListDateType.CREATED,
        description="기간 기준. CREATED 등록(수정)일시, DONE_AT 검진일",
    )
    start_date: date | None = Field(default=None, description="기간 시작일. 없으면 종료일 90일 전")
    end_date: date | None = Field(default=None, description="기간 종료일 (그날 포함). 없으면 오늘")
    center_codes: list[_CenterCode] | None = Field(
        default=None, description="이 병원코드들의 센터만. 병원 담당자는 범위 안에서만 본다"
    )
    size: int = Field(
        default=_LIST_PAGE_SIZE,
        ge=1,
        le=MAX_PAGE_SIZE,
        description=f"한 페이지 항목 수 (기본 {_LIST_PAGE_SIZE}, 최대 {MAX_PAGE_SIZE})",
    )

    @model_validator(mode="after")
    def _check_period(self) -> Self:
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("시작일은 종료일보다 늦을 수 없습니다.")
        return self

    @model_validator(mode="after")
    def _check_chip(self) -> Self:
        if self.chip is not None and self.chip not in EVALUATION_TAB_CHIPS[self.tab]:
            raise ValueError("이 탭에 없는 칩입니다.")
        return self


class EvaluationListSendCount(Schema):
    """발송 상태별 검사 수. 검토를 마친 검사만 센다."""

    unscheduled: int = Field(description="미예약")
    scheduled: int = Field(description="발송예약")
    sent: int = Field(description="발송완료")
    failed: int = Field(description="발송실패")
    canceled: int = Field(description="발송취소")


class EvaluationListFinding(Schema):
    """판정이 있는 검사 하나. 정상도 넣는다."""

    name: str = Field(description="소분류 이름")
    category: str | None = Field(description="유소견 카테고리 이름")
    level: EvaluationLevel = Field(description="판정 등급")


class EvaluationListItem(Schema):
    """유소견 현황 목록의 한 줄."""

    id: int = Field(description="검진 결과 번호")
    target_name: str = Field(
        description="수검자 이름. 관리자에게는 첫·끝 글자만 보인다 (홍*동, 두 글자는 김*)"
    )
    target_birthday: str | None = Field(
        description="수검자 생년월일 (YYYY-MM-DD). 관리자에게는 연도만 보인다 (1980-**-**)"
    )
    target_gender: int | None = Field(description="수검자 성별. 1 남, 2 여")
    center_code: str = Field(description="병원코드")
    center_name: str = Field(description="병원명")
    checkup_date: date = Field(description="검진일 (KST)")
    resv_type: ReservationType = Field(description="예약 방식")
    checkup_type: CheckupType = Field(description="검진 타입")
    edited_at: KstDatetime = Field(
        description="등록(수정)일시. 유소견 수정 시각, 없으면 처음 만든 시각"
    )
    patient_state: EvaluationPatientState = Field(description="수검자 한 명의 유소견 상태")
    review_required_count: int = Field(description="검토할 검사 수. 분류 보류도 센다")
    unclassified_count: int = Field(description="분류 보류(AI 가 판정하지 못했고 검토 전) 검사 수")
    send_round: int = Field(description="검사 가운데 가장 많이 발송한 횟수")
    send_count: EvaluationListSendCount = Field(description="발송 상태별 검사 수")
    findings: list[EvaluationListFinding] = Field(
        description="판정이 있는 검사들. 등급이 높은 순, 같으면 이름 순. "
        "분류가 끝나기 전이면 빈 목록"
    )
    account_name: str | None = Field(
        description="검토·판정 변경·발송 예약·취소를 마지막으로 한 사람. "
        "없거나 병원 담당자에게 가린 사람이면 null"
    )


class EvaluationListCategoryCount(Schema):
    name: str = Field(description="유소견 카테고리 이름")
    count: int = Field(description="수검자 수")


class EvaluationListResponse(Schema):
    """유소견 현황 목록. 판정할 검사가 없는 수검자는 목록과 건수에서 뺀다."""

    items: list[EvaluationListItem] = Field(description="이번 페이지의 항목")
    page_data: PageData = Field(description="페이지 정보. total 은 탭·칩·카테고리까지 건 수검자 수")
    tab_counts: dict[EvaluationListTab, int] = Field(
        description="탭별 수검자 수. 탭·칩·카테고리를 뺀 같은 조건으로 센다"
    )
    chip_counts: dict[EvaluationListChip, int] = Field(
        description="칩별 수검자 수. 탭·칩·카테고리를 뺀 같은 조건으로 센다. "
        "한 수검자가 여러 칩에 들 수 있다"
    )
    category_counts: list[EvaluationListCategoryCount] = Field(
        description="카테고리별 수검자 수. 화면 순서이고, 카테고리를 뺀 같은 조건으로 센다"
    )


@dataclass(frozen=True)
class EvaluationListFilter:
    """service → repository 전달용. 수검자 상태로 거르는 조건은 읽은 뒤에 건다."""

    date_type: EvaluationListDateType
    # UTC [시작, 끝)
    start_at: datetime
    end_at: datetime
    search: str | None
    center_codes: list[str] | None
    # None 이면 모든 센터 (관리자)
    center_ids: list[int] | None


class EvaluationListRow(NamedTuple):
    """조건에 맞는 수검자 한 명. 상태를 정하고 정렬하는 데 쓰는 값만 있다."""

    dispatch_id: int
    checkup_result_id: int
    evaluation_state: EvaluationState
    evaluation_edited_at: datetime | None
    created_at: datetime
    checkup_date: datetime

    @property
    def edited_at(self) -> datetime:
        return self.evaluation_edited_at or self.created_at


class EvaluationListJudgment(NamedTuple):
    """판정 대상 검사 하나의 판정과 상태. 상태 줄이 없으면 상태 값은 None 이다."""

    dispatch_id: int
    level: EvaluationLevel | None
    category: str | None
    review_status: EvaluationReviewStatus | None
    send_status: EvaluationItemSendStatus | None
    send_round: int
