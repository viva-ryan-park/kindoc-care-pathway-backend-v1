from dataclasses import dataclass
from datetime import date, datetime
from typing import Annotated

from pydantic import Field, StringConstraints

from app.core.schemas import RequestSchema, Schema
from app.enums.checkup_results import CheckupType, SummaryKind, SummaryState

# DB 칸 길이와 같게 둔다.
_TARGET_NAME_MAX_LENGTH = 50
_TARGET_PHONE_MAX_LENGTH = 50
_CENTER_CODE_MAX_LENGTH = 50
_SMALL_CHECKUP_CODE_MAX_LENGTH = 10
_MALE = 1
_FEMALE = 2

_TargetName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=_TARGET_NAME_MAX_LENGTH)
]
_TargetPhone = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=_TARGET_PHONE_MAX_LENGTH),
]
_CenterCode = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=_CENTER_CODE_MAX_LENGTH)
]
_SmallCheckupCode = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=_SMALL_CHECKUP_CODE_MAX_LENGTH
    ),
]


class CheckupResultDetailItem(RequestSchema):
    small_checkup_code: _SmallCheckupCode = Field(description="소분류 코드 (CH 뒤에 숫자)")
    # 빈 값은 서비스가 422 로 거절한다 (2026-12-17 결정). 앞뒤 공백은 기존처럼 그대로 둔다.
    value: str = Field(description="결과 값. 빈 문자열은 거절한다")


class CheckupResultCreateRequest(RequestSchema):
    target_name: _TargetName = Field(description="수검자 이름")
    target_gender: int = Field(ge=_MALE, le=_FEMALE, description="수검자 성별. 1 남, 2 여")
    target_birthday: date = Field(description="수검자 생년월일")
    target_phone: _TargetPhone = Field(description="수검자 연락처")
    is_third_party: bool = Field(description="정보제공동의. 거짓이면 거절한다")
    center_code: _CenterCode = Field(description="검진 센터 병원코드 (대소문자 상관없음)")
    checkup_type: CheckupType = Field(description="검진 타입")
    checkup_date: date = Field(description="검진일. 그날 0시(KST)로 저장한다")
    details: list[CheckupResultDetailItem] = Field(
        min_length=1, description="소분류별 결과 값. 하나 이상. CH673(종합소견)은 받지 않는다"
    )
    hospital_summary: str | None = Field(
        default=None,
        description="병원 소견. 앞뒤 공백은 지우고, 없거나 빈 글이면 병원 소견이 없다",
    )


class CheckupResultUpdateRequest(CheckupResultCreateRequest):
    """수정 요청. 병원 소견을 꼭 보낸다 (2026-12-18 결정)."""

    hospital_summary: str | None = Field(
        description="병원 소견. 꼭 보낸다. 지금과 같으면 그대로, 빈 글이나 null 이면 지운다"
    )


class CheckupResultCreateResponse(Schema):
    id: int = Field(description="검진 결과 번호")
    summary_state: SummaryState = Field(description="종합소견 상태")


@dataclass(frozen=True)
class CheckupResultCreateData:
    """service → repository 전달용."""

    target_name: str
    target_gender: int
    target_birthday: date
    center_id: int
    checkup_type: CheckupType
    checkup_date: datetime


@dataclass(frozen=True)
class CheckupResultDetailCreateData:
    small_checkup_id: int
    small_checkup_criteria_id: int | None
    value: str
    unit: str
    is_positive: bool | None
    is_warning: bool


@dataclass(frozen=True)
class CheckupResultDispatchCreateData:
    account_id: int
    target_phone: str
    is_third_party: bool
    # 소견 수정 시각. 등록·덮어쓰기마다 지금 시각 (기존 upsert 와 같음)
    summary_edited_at: datetime


@dataclass(frozen=True)
class CheckupResultSummaryCreateData:
    summary: str
    status: SummaryKind
    # 소견을 쓴 계정
    account_id: int


@dataclass(frozen=True)
class CheckupResultValueData:
    small_checkup_code: str
    value: str


@dataclass(frozen=True)
class WalkInCheckupResultData:
    """현장 검진 결과 한 건. 개별 등록과 일괄 등록 한 줄이 함께 쓴다."""

    target_name: str
    target_gender: int
    target_birthday: date
    target_phone: str
    is_third_party: bool
    center_code: str
    checkup_type: CheckupType
    checkup_date: date
    values: tuple[CheckupResultValueData, ...]
    # 병원 원래 소견. 없으면 None (개별 등록·수정은 hospitalSummary, 일괄 등록은 J열 CH673)
    hospital_summary: str | None = None


@dataclass(frozen=True)
class CheckupResultSaveResult:
    """일괄 등록 한 줄의 저장 결과. 새로 만들었으면 is_created 가 참, 덮어썼으면 거짓."""

    id: int
    is_created: bool
