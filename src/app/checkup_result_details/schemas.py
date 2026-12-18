from datetime import date

from pydantic import Field

from app.core.schemas import KstDatetime, Schema
from app.enums.checkup_results import (
    CheckupType,
    FollowUpSendState,
    ReservationType,
    SummaryKind,
    SummaryState,
)


class CheckupResultTarget(Schema):
    """수검자."""

    name: str = Field(description="이름")
    gender: int | None = Field(description="성별. 1 남, 2 여")
    birthday: date | None = Field(description="생년월일")
    phone: str = Field(description="연락처")
    is_third_party: bool = Field(description="정보제공동의")


class CheckupResultCheckup(Schema):
    """검진 정보."""

    center_code: str = Field(description="병원코드")
    center_name: str = Field(description="병원명")
    checkup_type: CheckupType = Field(description="검진 타입")
    checkup_date: date = Field(description="검진일 (KST)")


class CheckupResultItem(Schema):
    """결과 값 하나. 범위·그래프 값은 저장할 때 연결한 해석 기준에서 읽는다."""

    small_checkup_code: str = Field(description="소분류 코드. 소분류가 지워졌으면 빈 문자열")
    name: str = Field(description="소분류 이름. 소분류가 지워졌으면 빈 문자열")
    value: str = Field(description="결과 값")
    unit: str = Field(description="저장 당시 단위")
    is_positive: bool | None = Field(description="저장 당시 정성 기준")
    is_warning: bool = Field(description="저장할 때 기준 범위를 벗어났는지")
    male_min: float | None = Field(description="남성 정상 범위 최소. 해석 기준이 없으면 null")
    male_max: float | None = Field(description="남성 정상 범위 최대")
    female_min: float | None = Field(description="여성 정상 범위 최소")
    female_max: float | None = Field(description="여성 정상 범위 최대")
    basic_graph_type: int | None = Field(description="기본 그래프 종류. 해석 기준이 없으면 null")
    detail_graph_type: int | None = Field(description="상세 그래프 종류")


class CheckupResultGroup(Schema):
    """대분류·중분류 하나와 그 결과 값들. 저장한 순서다 (기존과 같음)."""

    large_checkup_code: str = Field(description="대분류 코드. 소분류가 지워졌으면 빈 문자열")
    large_checkup_name: str = Field(description="대분류 이름")

    middle_checkup_code: str = Field(description="중분류 코드. 소분류가 지워졌으면 빈 문자열")
    middle_checkup_name: str = Field(description="중분류 이름")
    items: list[CheckupResultItem] = Field(description="결과 값")


class CheckupResultSummaryItem(Schema):
    """가장 최근 종합소견 (AI 소견 또는 확정 소견)."""

    summary: str = Field(description="소견 내용")
    status: SummaryKind | None = Field(description="소견 구분")


class CheckupResultDetailResponse(Schema):
    """검진 결과 상세 (기존 상세·차트 두 API 를 합침, 2026-12-17 결정)."""

    id: int = Field(description="검진 결과 번호")
    resv_type: ReservationType = Field(description="예약 방식")
    summary_state: SummaryState = Field(description="종합소견 상태")
    send_state: FollowUpSendState = Field(
        description="추적관찰 발송 상태. 추적관찰 목록과 같은 규칙"
    )
    target: CheckupResultTarget = Field(description="수검자")
    checkup: CheckupResultCheckup = Field(description="검진 정보")
    result_groups: list[CheckupResultGroup] = Field(description="중분류별 결과 값")
    summary: CheckupResultSummaryItem | None = Field(
        description="가장 최근 종합소견(AI 소견 또는 확정 소견). 병원 소견은 빼고, 없으면 null"
    )
    hospital_summary: str | None = Field(
        description="병원 소견. 가장 최근의 병원 원래 소견, 없거나 지웠으면 null"
    )
    edited_at: KstDatetime = Field(
        description="등록(수정)일시. 소견 수정 시각, 없으면 처음 만든 시각"
    )
    created_at: KstDatetime = Field(description="결과 등록일. 진행 상태를 처음 만든 시각")
    account_name: str | None = Field(description="최근 작성자 이름. 계정이 지워졌으면 null")
