from datetime import date
from typing import Annotated

from pydantic import Field, StringConstraints

from app.core.schemas import KstDatetime, RequestSchema, Schema
from app.enums.checkup_results import (
    EvaluationLevel,
    EvaluationSendAction,
    EvaluationSendStatus,
    EvaluationState,
)

# DB 컬럼 길이와 같다.
_SMALL_CHECKUP_CODE_MAX_LENGTH = 10
_SmallCheckupCode = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=_SMALL_CHECKUP_CODE_MAX_LENGTH
    ),
]


class EvaluationItemSendInfo(Schema):
    """검사항목 하나의 발송 정보. 그 항목의 가장 나중 예약 줄이다."""

    state: EvaluationSendStatus = Field(description="예약 상태")
    send_date: date = Field(description="발송일 (KST)")
    state_changed_at: KstDatetime = Field(
        description="상태가 바뀐 시각. 예약이면 예약한 때, 성공·실패면 발송한 때, 취소면 취소한 때"
    )


class EvaluationConfirmItem(Schema):
    """확정한 뒤의 판정 하나. AI 가 판정하지 못한 항목은 넣지 않는다."""

    id: int = Field(description="판정 번호. 발송일 지정·취소 주소에 쓴다")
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
    send_info: EvaluationItemSendInfo | None = Field(
        description="발송 정보. 예약한 적이 없으면 null (미지정)"
    )


class EvaluationConfirmResponse(Schema):
    """확정한 뒤의 판정과 유소견 상태."""

    items: list[EvaluationConfirmItem] = Field(description="판정 결과")
    evaluation_state: EvaluationState = Field(description="유소견 상태")
    state_last_edited_at: KstDatetime | None = Field(
        description="유소견 상태가 마지막으로 바뀐 시각 (상태 이력의 가장 나중 줄). 없으면 null"
    )


class EvaluationRegistrant(Schema):
    id: int = Field(description="계정 번호")
    name: str = Field(description="이름")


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
    registrant: EvaluationRegistrant | None = Field(
        description="등록한 사람. 등록 사건에만 넣는다. 시스템 등록이거나 "
        "병원 담당자에게 가린 사람이면 null"
    )
