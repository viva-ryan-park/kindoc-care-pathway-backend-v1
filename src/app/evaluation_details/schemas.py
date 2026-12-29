from datetime import date
from typing import Literal, Self

from pydantic import Field, field_validator, model_validator

from app.core.schemas import KstDatetime, RequestSchema, Schema
from app.enums.checkup_results import (
    CheckupType,
    EvaluationCancelReason,
    EvaluationItemSendStatus,
    EvaluationLevel,
    EvaluationPatientState,
    EvaluationRequiredTextSource,
    EvaluationReviewStatus,
    EvaluationScheduleBlockReason,
    EvaluationSendDatePreset,
    EvaluationSendDateSource,
    ReservationType,
)
from app.lib.texts import normalize_text

# DB 의 TEXT 칸에 들어가는 길이
_TEXT_MAX_BYTES = 65_535
_ADDITIONAL_TEXT_MAX_LENGTH = 200


class EvaluationCyclePreset(Schema):
    """추적 주기를 고르면 잡히는 날."""

    cycle_months: int = Field(description="추적 주기(개월)")
    visit_date: date = Field(description="다시 검사할 날. 검진일에 주기를 더한 날")
    send_date: date = Field(description="발송일 (KST)")


class EvaluationFromTodayPreset(Schema):
    """오늘부터 세는 발송일."""

    key: EvaluationSendDatePreset = Field(
        description="선택지. TOMORROW 내일, TWO_WEEKS 2주 뒤, ONE_MONTH 한 달 뒤"
    )
    send_date: date = Field(description="발송일 (KST)")


class EvaluationSendDatePresets(Schema):
    """발송일 선택지."""

    cycle: list[EvaluationCyclePreset] = Field(description="검진일에서 3·6·9·12개월 주기")
    from_today: list[EvaluationFromTodayPreset] = Field(description="오늘(KST)부터 세는 날")


class EvaluationPatient(Schema):
    """수검자와 검진 정보. 유소견 화면의 동작으로 바뀌지 않는다."""

    id: int = Field(description="검진 결과 번호")
    target_name: str = Field(description="수검자 이름")
    target_birthday: date | None = Field(description="수검자 생년월일")
    target_gender: int | None = Field(description="수검자 성별. 1 남, 2 여")
    target_phone: str = Field(description="수검자 연락처")
    center_code: str = Field(description="병원코드")
    center_name: str = Field(description="병원명")
    center_tel: str | None = Field(description="병원 대표번호. 없으면 null")
    is_third_party: bool = Field(description="정보제공동의")
    checkup_date: date = Field(description="검진일 (KST). 발송일을 계산하는 기준")
    resv_type: ReservationType = Field(description="예약 방식")
    checkup_type: CheckupType = Field(description="검진 타입")
    send_date_presets: EvaluationSendDatePresets = Field(description="발송일 선택지")


class EvaluationLatestStateChange(Schema):
    created_at: KstDatetime = Field(description="유소견 상태가 마지막으로 바뀐 시각")


class EvaluationChanger(Schema):
    id: int = Field(description="계정 번호")
    name: str = Field(description="이름")


class EvaluationGuide(Schema):
    """방문 전 안내. 검토 전이면 지금 확정할 때 쓰일 문구다."""

    required_text: str = Field(description="필수 안내")
    required_text_source: EvaluationRequiredTextSource = Field(
        description="필수 안내의 출처. DEFAULT 시스템 기본 문구, CENTER_DEFAULT 병원 기본 문구, "
        "CUSTOM 이 검사만 고친 문구"
    )
    default_text: str = Field(description="지금 등급의 시스템 기본 문구")
    default_text_id: int = Field(description="시스템 기본 문구 번호")
    center_default_text: str | None = Field(
        description="병원이 지금 등급에 마지막으로 저장한 기본 문구. 없거나 해제했으면 null"
    )
    center_default_text_id: int | None = Field(
        description="병원 기본 문구의 가장 나중 줄 번호. 해제한 줄도 준다. 저장한 적이 없으면 null"
    )
    additional_text: str | None = Field(description="추가 안내. 없거나 검토 전이면 null")
    updated_at: KstDatetime | None = Field(description="마지막으로 고친 시각. 검토 전이면 null")
    updated_by: EvaluationChanger | None = Field(
        description="마지막으로 고친 사람. 없거나 병원 담당자에게 가린 사람이면 null"
    )


class EvaluationFollowup(Schema):
    """추적 설정. 검토 전이면 기준 주기로 계산한 값이다."""

    cycle_months: int = Field(
        description="지금 주기(개월). 0 은 즉시. 발송일을 직접 지정해도 원래 주기를 둔다"
    )
    default_cycle_months: int = Field(description="지금 등급의 기준 주기(개월)")
    visit_date: date | None = Field(description="다시 검사할 날. 즉시면 null")
    planned_send_date: date = Field(
        description="지금 예약하면 잡히는 발송일 (KST). 이미 잡힌 발송일은 검사의 sendDate"
    )
    planned_send_date_source: EvaluationSendDateSource = Field(
        description="발송일을 정한 방법. DEFAULT_CYCLE 기준 주기, SELECTED_CYCLE 고른 주기, "
        "CUSTOM 직접 지정"
    )
    updated_at: KstDatetime | None = Field(description="마지막으로 고친 시각. 검토 전이면 null")


class EvaluationItemCategory(Schema):
    """검사가 속한 유소견 카테고리. 소분류의 유소견 묶음이다."""

    name: str = Field(description="유소견 묶음 이름")
    display_name: str = Field(description="화면에 보이는 이름")


class EvaluationDetailItem(Schema):
    """판정 대상 검사 하나."""

    id: int = Field(description="판정 번호. 다시 분류하면 바뀐다")
    small_checkup_code: str = Field(description="소분류 코드")
    small_checkup_name: str = Field(description="소분류 이름")
    middle_checkup_code: str = Field(description="중분류 코드")
    middle_checkup_name: str = Field(description="중분류 이름")
    large_checkup_code: str = Field(description="대분류 코드")
    large_checkup_name: str = Field(description="대분류 이름")
    category: EvaluationItemCategory | None = Field(description="유소견 카테고리")
    level: EvaluationLevel | None = Field(
        description="판정 등급. null 이면 AI 가 판정하지 못한 검사다. "
        "reviewStatus 가 CONFIRMED 면 확인불가, 아니면 분류 보류"
    )
    ai_level: EvaluationLevel | None = Field(
        description="AI 가 낸 판정 등급. level 과 다르면 사람이 고친 것이다"
    )
    origin_value: str | None = Field(description="검진결과 값")
    ai_ref_value: str | None = Field(description="판정 참고치")
    ai_ref_unit: str | None = Field(
        description="판정 참고치 단위. AI 가 주지 않았으면 소분류의 단위"
    )
    normal_min: float | None = Field(
        description="정상 범위 최소 (수검자 성별, 이상). 기준이 없거나 "
        "판정 참고치 단위가 소분류 단위와 다르면 null"
    )
    normal_max: float | None = Field(
        description="정상 범위 최대 (수검자 성별, 이하). null 인 경우는 normalMin 과 같다"
    )
    review_status: EvaluationReviewStatus | None = Field(
        description="검토 상태. PENDING 검토 필요, CONFIRMED 검토 완료. "
        "검사별 상태가 만들어지지 않았으면 null"
    )
    reviewed_at: KstDatetime | None = Field(description="검토한 시각")
    reviewed_by: EvaluationChanger | None = Field(
        description="검토한 사람. 없거나 병원 담당자에게 가린 사람이면 null"
    )
    send_status: EvaluationItemSendStatus | None = Field(
        description="발송 상태. NONE 미예약, SCHEDULED 예약, SENT 발송 완료, FAILED 발송 실패, "
        "CANCELED 예약 취소"
    )
    send_date: date | None = Field(description="지금 예약이나 마지막 발송의 발송일 (KST)")
    send_round: int | None = Field(description="발송에 성공한 횟수")
    sent_level: EvaluationLevel | None = Field(description="마지막으로 보냈을 때의 판정 등급")
    cancel_reason: EvaluationCancelReason | None = Field(
        description="예약이 취소된 까닭. DIRECT 직접 취소, RECLASSIFY 다시 분류, "
        "JUDGMENT_CHANGE 판정 변경(미예약으로 돌아간다)"
    )
    doctor_note: str | None = Field(
        description="의료진 소견. 병원 내부용이라 수검자에게 보내지 않는다"
    )
    active_schedule_id: int | None = Field(
        description="예약 중이거나 발송 결과를 기다리는 예약 번호. 없으면 null"
    )
    guide: EvaluationGuide | None = Field(description="방문 전 안내. 판정이 없으면 null")
    followup: EvaluationFollowup | None = Field(description="추적 설정. 판정이 없으면 null")
    schedule_block_reason: EvaluationScheduleBlockReason | None = Field(
        description="예약하거나 발송일을 바꿀 수 없는 까닭. 할 수 있으면 null. "
        "NOT_REVIEWED 검토 전이거나 판정 없음, ALREADY_SENT 같은 판정으로 이미 발송, "
        "SEND_RESULT_PENDING 발송 결과를 기다림, "
        "DATE_RESELECT_REQUIRED 직접 지정한 발송일이 지남"
    )


class EvaluationDetailResponse(Schema):
    """유소견 상세."""

    patient: EvaluationPatient = Field(description="수검자와 검진 정보")
    patient_state: EvaluationPatientState = Field(description="수검자 한 명의 유소견 상태")
    latest_state_change: EvaluationLatestStateChange | None = Field(
        description="마지막 유소견 상태 변경. 시스템이 바꾼 것도 포함한다. 이력이 없으면 null"
    )
    items: list[EvaluationDetailItem] = Field(
        description="판정 대상 검사들. 분류중이거나 AI 처리에 실패했으면 빈 목록"
    )


class EvaluationReviewItem(RequestSchema):
    """확정하거나 판정을 바꿀 검사 하나."""

    evaluation_id: int = Field(description="판정 번호. 상세의 items[].id")
    current_level: EvaluationLevel | None = Field(
        description="화면이 본 판정 등급. 상세의 items[].level 을 그대로 보낸다. "
        "지금 등급과 다르면 409"
    )
    level: EvaluationLevel | None = Field(
        description="확정할 판정 등급. 검토만 하면 currentLevel 과 같은 값. "
        "null 은 확인불가로 닫는 것이고 분류 보류인 검사에만 쓴다"
    )
    current_active_schedule_id: int | None = Field(
        default=None,
        description="화면이 본 예약 번호. 상세의 items[].activeScheduleId. "
        "판정을 바꿀 때 지금 예약과 다르면 409. 빼면 대조하지 않는다",
    )
    current_default_text_id: int | None = Field(
        default=None,
        description="화면이 본 시스템 기본 문구. 상세의 items[].guide.defaultTextId. "
        "문구 내용이 바뀌었으면 409. 빼면 대조하지 않는다. 판정을 바꿀 때는 뺀다",
    )
    current_center_default_text_id: int | None = Field(
        default=None,
        description="화면이 본 병원 기본 문구. 상세의 items[].guide.centerDefaultTextId. "
        "대조하는 방법은 currentDefaultTextId 와 같다",
    )


class EvaluationReviewRequest(RequestSchema):
    items: list[EvaluationReviewItem] = Field(
        min_length=1, description="확정할 검사들. 같은 검사를 두 번 넣을 수 없다"
    )

    @model_validator(mode="after")
    def _check_duplicates(self) -> Self:
        _check_duplicate_evaluations([item.evaluation_id for item in self.items])
        return self


class EvaluationReviewResponse(Schema):
    items: list[EvaluationDetailItem] = Field(description="바뀐 검사들. 상세의 items 와 같은 모양")


class EvaluationSendScheduleItem(RequestSchema):
    """발송일을 지정할 검사 하나."""

    evaluation_id: int = Field(description="판정 번호. 상세의 items[].id")
    current_send_status: EvaluationItemSendStatus = Field(
        description="화면이 본 발송 상태. 상세의 items[].sendStatus. 지금 상태와 다르면 409"
    )
    current_level: EvaluationLevel = Field(
        description="화면이 본 판정 등급. 상세의 items[].level. 지금 등급과 다르면 409"
    )
    current_active_schedule_id: int | None = Field(
        description="화면이 본 예약 번호. 상세의 items[].activeScheduleId. 지금 예약과 다르면 409"
    )
    current_followup_updated_at: KstDatetime = Field(
        description="화면이 본 추적 설정의 수정 시각. 상세의 items[].followup.updatedAt. "
        "그 뒤에 바뀌었으면 409"
    )
    send_date: date = Field(
        description="발송일 (KST). 운영은 내일부터, 그 밖의 환경은 오늘부터. "
        "주기를 고르면 상세의 발송일 선택지에 있는 그 주기의 발송일을 보낸다"
    )
    cycle_months: Literal[0, 1, 3, 6, 9, 12] | None = Field(
        description="고른 추적 주기(개월). 0 은 즉시. 발송일을 직접 지정하면 null 이고 "
        "앞 주기를 그대로 둔다. 0 과 1 은 기준 주기일 때만 고른다"
    )


class EvaluationSendScheduleRequest(RequestSchema):
    items: list[EvaluationSendScheduleItem] = Field(
        min_length=1, description="발송일을 지정할 검사들. 같은 검사를 두 번 넣을 수 없다"
    )

    @model_validator(mode="after")
    def _check_duplicates(self) -> Self:
        _check_duplicate_evaluations([item.evaluation_id for item in self.items])
        return self


class EvaluationSendScheduleResponse(Schema):
    items: list[EvaluationDetailItem] = Field(
        description="발송일을 지정한 검사들. 상세의 items 와 같은 모양"
    )


class EvaluationDoctorNoteRequest(RequestSchema):
    doctor_note: str | None = Field(
        description="의료진 소견. 앞뒤 공백은 지운다. null 이거나 공백뿐이면 소견을 지운다. "
        "UTF-8 65,535바이트까지"
    )

    @field_validator("doctor_note")
    @classmethod
    def _normalize_doctor_note(cls, value: str | None) -> str | None:
        note = (value or "").strip()
        _check_text_bytes(note, "의료진 소견은")
        return note or None


class EvaluationDoctorNoteResponse(Schema):
    evaluation_id: int = Field(description="판정 번호")
    doctor_note: str | None = Field(description="저장한 의료진 소견. 지웠으면 null")


class EvaluationGuideRequest(RequestSchema):
    """검사 하나의 방문 전 안내. 필수 안내와 추가 안내를 함께 바꾼다."""

    current_level: EvaluationLevel = Field(
        description="화면이 본 판정 등급. 상세의 items[].level. 지금 등급과 다르면 409"
    )
    current_guide_updated_at: KstDatetime | None = Field(
        description="화면이 본 안내의 수정 시각. 상세의 items[].guide.updatedAt. "
        "그 뒤에 바뀌었으면 409"
    )
    required_text: str = Field(
        description="필수 안내. 앞뒤 공백은 지운다. 공백뿐이면 400. UTF-8 65,535바이트까지"
    )
    additional_text: str | None = Field(
        description="추가 안내. 앞뒤 공백은 지운다. null 이거나 공백뿐이면 지운다. 200자까지"
    )
    is_center_default: bool = Field(
        default=False,
        description="필수 안내를 병원 기본 문구로도 저장할지. "
        "경계와 질환의심은 두 등급에 함께 저장한다",
    )
    current_center_default_text_id: int | None = Field(
        default=None,
        description="화면이 본 병원 기본 문구. 상세의 items[].guide.centerDefaultTextId. "
        "isCenterDefault 가 true 면 꼭 보내고(없으면 null), 지금 번호와 다르면 409",
    )

    @field_validator("required_text")
    @classmethod
    def _normalize_required_text(cls, value: str) -> str:
        text = normalize_text(value)
        if not text:
            raise ValueError("필수 안내를 입력해 주세요.")
        _check_text_bytes(text, "필수 안내는")
        return text

    @field_validator("additional_text")
    @classmethod
    def _normalize_additional_text(cls, value: str | None) -> str | None:
        text = normalize_text(value or "")
        if len(text) > _ADDITIONAL_TEXT_MAX_LENGTH:
            raise ValueError(f"추가 안내는 {_ADDITIONAL_TEXT_MAX_LENGTH}자를 넘을 수 없습니다.")
        return text or None

    @model_validator(mode="after")
    def _check_center_default_text(self) -> Self:
        if self.is_center_default and "current_center_default_text_id" not in self.model_fields_set:
            raise ValueError("currentCenterDefaultTextId 가 필요합니다.")
        return self


class EvaluationGuideResponse(Schema):
    item: EvaluationDetailItem = Field(description="고친 검사. 상세의 items 와 같은 모양")


class EvaluationAlimtalkPreviewResponse(Schema):
    """수검자가 받을 유소견 알림톡."""

    emphasis_subtitle: str = Field(description="강조 표기의 보조 문구")
    emphasis_title: str = Field(description="강조 표기의 제목")
    body: str = Field(description="본문. 줄바꿈은 LF")
    buttons: list[str] = Field(description="버튼 이름. 보이는 순서")


def _check_text_bytes(text: str, label: str) -> None:
    if len(text.encode()) > _TEXT_MAX_BYTES:
        raise ValueError(f"{label} UTF-8 {_TEXT_MAX_BYTES:,}바이트를 넘을 수 없습니다.")


def _check_duplicate_evaluations(evaluation_ids: list[int]) -> None:
    if len(set(evaluation_ids)) != len(evaluation_ids):
        raise ValueError("같은 판정을 두 번 보낼 수 없습니다.")
