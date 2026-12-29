from dataclasses import dataclass
from datetime import date, datetime

from pydantic import Field

from app.core.schemas import KstDatetime, RequestSchema, Schema
from app.enums.checkup_results import (
    EvaluationItemSendStatus,
    EvaluationLevel,
    EvaluationSendAction,
    EvaluationSendStatus,
)


@dataclass(frozen=True)
class EvaluationReviewData:
    """확정하거나 판정을 바꿀 검사 하나. current_ 로 시작하는 값은 화면이 본 값이다."""

    evaluation_id: int
    current_level: EvaluationLevel | None
    # None 은 확인불가
    level: EvaluationLevel | None
    current_active_schedule_id: int | None
    current_default_text_id: int | None
    current_center_default_text_id: int | None
    # 요청에 있던 필드 이름. 빠진 값은 대조하지 않는다
    provided_fields: frozenset[str]


@dataclass(frozen=True)
class EvaluationSendScheduleData:
    """발송일을 지정할 검사 하나. current_ 로 시작하는 값은 화면이 본 값이다."""

    evaluation_id: int
    current_send_status: EvaluationItemSendStatus
    current_level: EvaluationLevel
    current_active_schedule_id: int | None
    current_followup_updated_at: datetime
    send_date: date
    # 고른 추적 주기(개월). None 은 발송일을 직접 지정한 것이다
    cycle_months: int | None


@dataclass(frozen=True)
class EvaluationGuideData:
    """고칠 안내. current_ 로 시작하는 값은 화면이 본 값이다. 문구는 정리한 값이다."""

    current_level: EvaluationLevel
    current_guide_updated_at: datetime | None
    required_text: str
    additional_text: str | None
    # 필수 안내를 병원 기본 문구로도 저장할지
    is_center_default: bool
    current_center_default_text_id: int | None


@dataclass(frozen=True)
class DoctorNoteChange:
    """의료진 소견을 저장한 결과. 감사 기록에 쓴다."""

    small_checkup_code: str
    old_note: str | None
    new_note: str | None


class EvaluationRegistrant(Schema):
    id: int = Field(description="계정 번호")
    name: str = Field(description="이름")


class EvaluationSendScheduleCancelRequest(RequestSchema):
    current_active_schedule_id: int | None = Field(
        default=None,
        description="화면이 본 예약 번호. 상세의 items[].activeScheduleId. "
        "지금 예약과 다르면 409. 빼면 대조하지 않는다",
    )


class EvaluationSendScheduleCancelResponse(Schema):
    evaluation_id: int = Field(description="판정 번호")
    send_date: date = Field(description="취소한 예약의 발송일 (KST)")
    send_state: EvaluationSendStatus = Field(description="예약 상태. 언제나 CANCEL")


class EvaluationSendScheduleLogItem(Schema):
    """발송 예약 이력 한 줄. 저장한 줄이 아니라 사건이다."""

    small_checkup_code: str = Field(description="소분류 코드")
    small_checkup_name: str = Field(description="소분류 이름")
    action: EvaluationSendAction = Field(
        description="사건. 등록 REGISTERED, 발송 성공 SENT, 발송 실패 FAILED, 취소 CANCELLED"
    )
    send_date: date = Field(description="그 예약의 발송일 (KST)")
    occurred_at: KstDatetime = Field(description="사건이 일어난 시각")
    registrant: EvaluationRegistrant | None = Field(
        description="등록한 사람. 등록 사건에만 넣는다. 시스템 등록이거나 "
        "병원 담당자에게 가린 사람이면 null"
    )
