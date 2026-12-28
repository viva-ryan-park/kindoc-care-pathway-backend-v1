from dataclasses import dataclass
from datetime import date, datetime
from typing import Annotated, Self

from pydantic import Field, StringConstraints, model_validator

from app.core.constants import MAX_PAGE_SIZE
from app.core.pagination import PageQuery
from app.core.responses import PageData
from app.core.schemas import KstDatetime, RequestSchema, Schema
from app.enums.checkup_results import (
    CheckupType,
    EvaluationLevel,
    EvaluationListDateType,
    EvaluationSendAction,
    EvaluationSendStatus,
    EvaluationState,
    ReservationType,
)

# DB 칸 길이와 같다 (수검자 이름, 센터 병원코드, 소분류 코드).
_TARGET_NAME_MAX_LENGTH = 50
_CENTER_CODE_MAX_LENGTH = 50
_SMALL_CHECKUP_CODE_MAX_LENGTH = 10
# 유소견 현황 목록 한 페이지 항목 수. 공통 기본값(20)과 다르다.
_LIST_PAGE_SIZE = 50

_CenterCode = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=_CENTER_CODE_MAX_LENGTH)
]
_SmallCheckupCode = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=_SMALL_CHECKUP_CODE_MAX_LENGTH
    ),
]


class EvaluationFilterQuery(RequestSchema):
    """유소견 현황 검색 조건 (쿼리 파라미터). 모두 선택. 목록과 내려받기가 같이 쓴다.

    화면이 쓰는 조건만 둔다. 검진 타입은 고정하지 않는다.
    """

    date_type: EvaluationListDateType = Field(
        default=EvaluationListDateType.CREATED,
        description="기간 기준. CREATED 등록(수정)일시, DONE_AT 검진일",
    )
    start_date: date | None = Field(default=None, description="기간 시작일. 없으면 종료일 90일 전")
    end_date: date | None = Field(default=None, description="기간 종료일 (그날 포함). 없으면 오늘")
    search: str | None = Field(
        default=None,
        max_length=_TARGET_NAME_MAX_LENGTH,
        description="이름 또는 생년월일(예: 1980-01)에 이 글자가 들어간 결과만",
    )
    evaluation_state: EvaluationState | None = Field(default=None, description="이 유소견 상태만")
    center_codes: list[_CenterCode] | None = Field(
        default=None, description="이 병원코드들의 센터만. 병원 담당자는 범위 안에서만 본다"
    )
    small_checkup_codes: list[_SmallCheckupCode] | None = Field(
        default=None, description="이 소분류 코드 중 하나라도 높음(HIGH) 판정인 결과만"
    )

    @model_validator(mode="after")
    def _check_period(self) -> Self:
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("시작일은 종료일보다 늦을 수 없습니다.")
        return self


class EvaluationListQuery(PageQuery, EvaluationFilterQuery):
    """유소견 현황 목록 검색 조건과 페이지."""

    size: int = Field(
        default=_LIST_PAGE_SIZE,
        ge=1,
        le=MAX_PAGE_SIZE,
        description=f"한 페이지 항목 수 (기본 {_LIST_PAGE_SIZE}, 최대 {MAX_PAGE_SIZE})",
    )


@dataclass(frozen=True)
class EvaluationCsv:
    """내려받을 CSV 파일. 본문은 엑셀이 한글을 읽도록 BOM 이 붙은 UTF-8 이다."""

    file_name: str
    content: bytes


class EvaluationListEvaluation(Schema):
    """목록 한 줄의 판정 하나. AI 가 판정하지 못한 항목은 넣지 않는다."""

    small_checkup_code: str = Field(description="소분류 코드")
    small_checkup_name: str = Field(description="소분류 이름")
    middle_checkup_code: str = Field(description="중분류 코드")
    middle_checkup_name: str = Field(description="중분류 이름")
    large_checkup_code: str = Field(description="대분류 코드")
    large_checkup_name: str = Field(description="대분류 이름")
    level: EvaluationLevel = Field(description="판정 등급")
    origin_value: str | None = Field(description="검진결과 값")
    ai_ref_value: str | None = Field(description="판정 참고치")
    ai_ref_unit: str | None = Field(description="판정 참고치 단위")


class EvaluationSendCount(Schema):
    """검사항목별 발송 현황 건수. 항목마다 가장 나중 예약 줄 하나만 센다."""

    reserved: int = Field(description="예약")
    success: int = Field(description="발송 성공")
    fail: int = Field(description="발송 실패")
    cancel: int = Field(description="취소")
    unset: int = Field(description="미지정. 판정 항목 가운데 예약 줄이 없는 것")


class EvaluationSendInfo(Schema):
    """목록 한 줄의 발송 현황."""

    send_date: date | None = Field(description="발송예정일. 예약 중인 날짜 가운데 가장 이른 날")
    send_count: EvaluationSendCount = Field(description="발송 현황 건수")


class EvaluationListItem(Schema):
    """유소견 현황 목록의 한 줄. 이름·생년월일 가리기는 화면이 한다."""

    id: int = Field(description="검진 결과 번호")
    resv_type: ReservationType = Field(description="예약 방식")
    checkup_type: CheckupType = Field(description="검진 타입")
    center_code: str = Field(description="병원코드")
    center_name: str = Field(description="병원명")
    target_name: str = Field(
        description="수검자 이름. 관리자에게는 첫·끝 글자만 보인다 (홍*동, 두 글자는 김*)"
    )
    target_birthday: str | None = Field(
        description="수검자 생년월일 (YYYY-MM-DD). 관리자에게는 연도만 보인다 (1980-**-**)"
    )
    target_gender: int | None = Field(description="수검자 성별. 1 남, 2 여")
    checkup_date: date = Field(description="검진일 (KST)")
    is_third_party: bool = Field(description="정보제공동의")
    evaluation_state: EvaluationState = Field(description="유소견 상태")
    is_changed_after_confirm: bool = Field(
        description="확정 후 결과 변경. 유소견을 확정한 뒤 검사값이 바뀌었다. 다시 확정하면 꺼진다"
    )
    edited_at: KstDatetime = Field(
        description="등록(수정)일시. 유소견 수정 시각, 없으면 처음 만든 시각"
    )
    account_name: str | None = Field(description="최근 작성자 이름. 계정이 지워졌으면 null")
    evaluations: list[EvaluationListEvaluation] = Field(description="판정 결과")
    send_info: EvaluationSendInfo = Field(description="발송 현황")


class EvaluationListResponse(Schema):
    """유소견 현황 목록. 상태별 건수는 유소견 상태 필터를 뺀 같은 조건으로 센다."""

    items: list[EvaluationListItem] = Field(description="이번 페이지의 항목")
    page_data: PageData = Field(description="페이지 정보. total 은 유소견 상태 필터까지 건 건수")
    evaluation_state_counts: dict[EvaluationState, int] = Field(description="유소견 상태별 건수")


class EvaluationItemSendInfo(Schema):
    """검사항목 하나의 발송 정보. 그 항목의 가장 나중 예약 줄이다."""

    state: EvaluationSendStatus = Field(description="예약 상태")
    send_date: date = Field(description="발송일 (KST)")
    state_changed_at: KstDatetime = Field(
        description="상태가 바뀐 시각. 예약이면 예약한 때, 성공·실패면 발송한 때, 취소면 취소한 때"
    )


class EvaluationDetailItem(EvaluationListEvaluation):
    """유소견 상세의 판정 하나. AI 가 판정하지 못한 항목은 넣지 않는다."""

    id: int = Field(description="판정 번호. 발송일 지정·취소 주소에 쓴다")
    send_info: EvaluationItemSendInfo | None = Field(
        description="발송 정보. 예약한 적이 없으면 null (미지정)"
    )


class EvaluationDetailResponse(Schema):
    """유소견 상세의 판정과 유소견 상태. 상세 화면 위쪽의 상태·변경 시각도 여기서 준다."""

    items: list[EvaluationDetailItem] = Field(description="판정 결과")
    evaluation_state: EvaluationState = Field(description="유소견 상태")
    is_changed_after_confirm: bool = Field(
        description="확정 후 결과 변경. 유소견을 확정한 뒤 검사값이 바뀌었다. 다시 확정하면 꺼진다"
    )
    state_last_edited_at: KstDatetime | None = Field(
        description="유소견 상태가 마지막으로 바뀐 시각 (상태 이력의 가장 나중 줄). 없으면 null"
    )


class EvaluationStateLogChanger(Schema):
    id: int = Field(description="계정 번호")
    name: str = Field(description="이름")


class EvaluationStateLogItem(Schema):
    id: int = Field(description="상태 이력 번호")
    evaluation_state: EvaluationState = Field(description="바뀐 뒤 유소견 상태")
    changed_at: KstDatetime = Field(description="바꾼 시각")
    changer: EvaluationStateLogChanger | None = Field(
        description="바꾼 사람. 시스템 처리이거나 병원 담당자에게 가린 사람이면 null"
    )


class EvaluationEditValue(RequestSchema):
    small_checkup_code: _SmallCheckupCode = Field(description="판정 항목의 소분류 코드")
    level: EvaluationLevel = Field(description="고칠 판정 등급")


class EvaluationConfirmRequest(RequestSchema):
    edit_values: list[EvaluationEditValue] = Field(
        description="함께 고칠 판정 등급. 보낸 항목만 고치고, 빈 목록이면 확정만 한다"
    )


class EvaluationSendScheduleRequest(RequestSchema):
    send_date: date = Field(
        description="발송일 (KST). 운영은 내일부터, 그 밖의 환경은 오늘부터. 지난 날은 안 된다"
    )


class EvaluationSendScheduleResponse(Schema):
    evaluation_id: int = Field(description="판정 번호")
    send_date: date = Field(description="발송일. 취소면 취소한 예약의 발송일")
    send_state: EvaluationSendStatus = Field(
        description="예약 상태. 지정이면 RESERVED, 취소면 CANCEL"
    )


class EvaluationSendScheduleLogItem(Schema):
    """발송 예약 이력 한 줄. 저장한 줄이 아니라 사건이다."""

    small_checkup_code: str = Field(description="소분류 코드")
    small_checkup_name: str = Field(description="소분류 이름")
    action: EvaluationSendAction = Field(
        description="사건. 등록 REGISTERED, 발송 성공 SENT, 발송 실패 FAILED, 취소 CANCELLED"
    )
    send_date: date = Field(description="그 예약의 발송일 (KST)")
    occurred_at: KstDatetime = Field(description="사건이 일어난 시각")
    registrant: EvaluationStateLogChanger | None = Field(
        description="등록한 사람. 등록 사건에만 넣는다. 시스템 등록이거나 "
        "병원 담당자에게 가린 사람이면 null"
    )


@dataclass(frozen=True)
class EvaluationListFilter:
    """service → repository 전달용. 유소견 상태는 목록에만 걸고 건수에는 걸지 않아 따로 넘긴다."""

    date_type: EvaluationListDateType
    # UTC [시작, 끝)
    start_at: datetime
    end_at: datetime
    search: str | None
    center_codes: list[str] | None
    small_checkup_codes: list[str] | None
    # None 이면 모든 센터 (관리자)
    center_ids: list[int] | None
