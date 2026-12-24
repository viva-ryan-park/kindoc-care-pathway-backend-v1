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
    EndoscopyType,
    FollowUpReportDateType,
    FollowUpSendState,
    ReservationType,
)
from app.enums.health_ages import HealthAgeOrgan
from app.lib.timezones import KST

# DB 칸 길이와 같다 (수검자 이름, 센터 병원코드).
_TARGET_NAME_MAX_LENGTH = 50
_CENTER_CODE_MAX_LENGTH = 50
# 추적관찰 목록 한 페이지 항목 수. 공통 기본값(20)과 다르다.
_LIST_PAGE_SIZE = 50

_CenterCode = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=_CENTER_CODE_MAX_LENGTH)
]


class FollowUpReportListQuery(PageQuery):
    """추적관찰 목록 검색 조건과 페이지 (쿼리 파라미터). 모두 선택."""

    size: int = Field(
        default=_LIST_PAGE_SIZE,
        ge=1,
        le=MAX_PAGE_SIZE,
        description=f"한 페이지 항목 수 (기본 {_LIST_PAGE_SIZE}, 최대 {MAX_PAGE_SIZE})",
    )
    date_type: FollowUpReportDateType = Field(
        default=FollowUpReportDateType.CREATED,
        description="기간 기준. CREATED 등록(수정)일시, DONE_AT 검진일, SEND_AT 발송(예정)일",
    )
    start_date: date | None = Field(default=None, description="기간 시작일. 없으면 종료일 90일 전")
    end_date: date | None = Field(default=None, description="기간 종료일 (그날 포함). 없으면 오늘")
    search: str | None = Field(
        default=None,
        max_length=_TARGET_NAME_MAX_LENGTH,
        description="이름 또는 생년월일(예: 1980-01)에 이 글자가 들어간 결과만",
    )
    send_state: FollowUpSendState | None = Field(default=None, description="이 발송 상태만")
    checkup_type: CheckupType | None = Field(default=None, description="이 검진 타입만")
    resv_type: ReservationType | None = Field(default=None, description="이 예약 방식만")
    center_codes: list[_CenterCode] | None = Field(
        default=None, description="이 병원코드들의 센터만. 병원 담당자는 범위 안에서만 본다"
    )
    is_correction_send_required: bool | None = Field(
        default=None, description="true 면 정정 발송 필요인 건만, false 면 아닌 건만"
    )

    @model_validator(mode="after")
    def _check_period(self) -> Self:
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("시작일은 종료일보다 늦을 수 없습니다.")
        return self


class FollowUpReportListItem(Schema):
    """추적관찰 목록의 한 줄. 이름·생년월일 가리기는 화면이 한다."""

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
    send_state: FollowUpSendState = Field(description="발송 상태")
    edited_at: KstDatetime = Field(
        description="등록(수정)일시. 등록, 결과 수정, 발송 예약·취소 중 가장 최근 시각"
    )
    send_date: date | None = Field(description="발송(예정)일")
    is_changed_after_reservation: bool = Field(
        description="예약 후 결과 변경. 발송예약 중 검사값이 바뀌었다. "
        "다시 예약하거나 예약을 취소하면 꺼진다"
    )
    is_correction_send_required: bool = Field(
        description="정정 발송 필요. 발송성공한 뒤 검사값이 바뀌었다. 다시 발송성공하면 꺼진다"
    )
    account_name: str | None = Field(description="최근 변경자 이름. 계정이 지워졌으면 null")


class FollowUpReportListResponse(Schema):
    """추적관찰 목록. 발송 상태별 건수는 발송 상태 필터를 뺀 같은 조건으로 센다."""

    items: list[FollowUpReportListItem] = Field(description="이번 페이지의 항목")
    page_data: PageData = Field(description="페이지 정보. total 은 발송 상태 필터까지 건 건수")
    send_state_counts: dict[FollowUpSendState, int] = Field(description="발송 상태별 건수")


@dataclass(frozen=True)
class FollowUpReportListFilter:
    """service → repository 전달용. 발송 상태는 목록에만 걸고 건수에는 걸지 않아 따로 넘긴다."""

    date_type: FollowUpReportDateType
    # 발송(예정)일 기준에 쓰는 KST 날짜 [시작, 끝]
    start_date: date
    end_date: date
    # 나머지 기준에 쓰는 UTC [시작, 끝)
    start_at: datetime
    end_at: datetime
    search: str | None
    checkup_type: CheckupType | None
    resv_type: ReservationType | None
    center_codes: list[str] | None
    is_correction_send_required: bool | None
    # None 이면 모든 센터 (관리자)
    center_ids: list[int] | None


class FollowUpStateLogChanger(Schema):
    id: int = Field(description="계정 번호")
    name: str = Field(description="이름")


class FollowUpStateLogItem(Schema):
    id: int = Field(description="상태 이력 번호")
    send_state: FollowUpSendState = Field(
        description="바뀐 뒤 추적관찰 발송 상태. 검진 결과를 등록한 줄은 AVAILABLE"
    )
    send_date: date | None = Field(description="발송 예약할 때 고른 날짜")
    changed_at: KstDatetime = Field(description="바꾼 시각")
    changer: FollowUpStateLogChanger | None = Field(
        description="바꾼 사람. 시스템 처리이거나 병원 담당자에게 가린 사람이면 null"
    )


class FollowUpReportTarget(Schema):
    """보고서의 수검자. 이름은 누구에게나 가려서 준다."""

    name: str = Field(description="이름. 첫 글자와 끝 글자만 보인다")
    gender: int | None = Field(description="성별. 1 남, 2 여")
    age: int | None = Field(description="검진일의 만 나이. 생년월일이 없으면 null")


class FollowUpReportCheckup(Schema):
    center_name: str = Field(description="병원명")
    checkup_type: CheckupType = Field(description="검진 타입")
    checkup_date: date = Field(description="검진일 (KST)")


class EndoscopyReading(Schema):
    endoscopy_type: EndoscopyType = Field(description="내시경 구분")
    name: str = Field(description="검사 이름")
    content: str = Field(description="판독문. 입력한 결과 값 그대로다")


class FollowUpReportItem(Schema):
    """검사 항목 하나. 범위·그래프 값은 저장할 때 연결한 해석 기준, 설명은 지금 소분류 값이다."""

    small_checkup_code: str = Field(description="소분류 코드. 소분류가 지워졌으면 빈 문자열")
    name: str = Field(description="소분류 이름. 소분류가 지워졌으면 빈 문자열")
    value: str = Field(description="결과 값")
    unit: str = Field(description="저장 당시 단위")
    is_positive: bool | None = Field(description="저장 당시 정성 기준")
    is_warning: bool = Field(description="주의 항목인지. 저장할 때 기준 범위를 벗어났으면 true")
    male_min: float | None = Field(description="남성 정상 범위 최소. 해석 기준이 없으면 null")
    male_max: float | None = Field(description="남성 정상 범위 최대")
    female_min: float | None = Field(description="여성 정상 범위 최소")
    female_max: float | None = Field(description="여성 정상 범위 최대")
    basic_graph_type: int | None = Field(description="기본 그래프 종류. 해석 기준이 없으면 null")
    detail_graph_type: int | None = Field(description="상세 그래프 종류")
    description: str = Field(description="검사 설명. 없으면 빈 문자열")
    method: str = Field(description="검사 방법. 없으면 빈 문자열")
    precaution: str = Field(description="주의사항. 없으면 빈 문자열")
    target_gender: int | None = Field(
        description="검사 대상 성별. 1 남, 2 여, 3 공통. 소분류가 지워졌거나 정하지 않았으면 null"
    )
    sources: list[str] = Field(description="참고 출처. 없으면 빈 목록")


class FollowUpReportGroup(Schema):
    """대분류·중분류 하나와 그 검사 항목들. 저장한 순서다."""

    large_checkup_code: str = Field(description="대분류 코드. 소분류가 지워졌으면 빈 문자열")
    large_checkup_name: str = Field(description="대분류 이름")
    middle_checkup_code: str = Field(description="중분류 코드. 소분류가 지워졌으면 빈 문자열")
    middle_checkup_name: str = Field(description="중분류 이름")
    items: list[FollowUpReportItem] = Field(description="검사 항목")


class FollowUpReportHealthAge(Schema):
    organ: HealthAgeOrgan = Field(description="부위")
    health_age: float = Field(description="건강나이 (세)")
    peer_rank: int | None = Field(
        description="또래 순위. 상위 몇 %인지 1~100. 순위표가 없으면 null"
    )
    best_age_difference: int | None = Field(
        description="또래 1위의 건강나이에서 실제 나이를 뺀 값 (세). 순위표가 없으면 null"
    )


class FollowUpReportResponse(Schema):
    """추적관찰 보고서 한 벌. 지금 저장된 값이다."""

    id: int = Field(description="검진 결과 번호")
    target: FollowUpReportTarget = Field(description="수검자")
    checkup: FollowUpReportCheckup = Field(description="검진 정보")
    hospital_summary: str | None = Field(
        description="병원 소견. 가장 최근의 병원 원래 소견, 없거나 지웠으면 null"
    )
    endoscopy_readings: list[EndoscopyReading] = Field(
        description="내시경 판독문. 값이 있는 것만, 저장한 순서다. 검사 항목에도 그대로 있다"
    )
    health_ages: list[FollowUpReportHealthAge] = Field(
        description="부위별 건강나이. 받지 못한 부위는 빠진다"
    )
    result_groups: list[FollowUpReportGroup] = Field(description="중분류별 검사 항목")


class SendReservationRequest(RequestSchema):
    checkup_result_ids: list[int] = Field(
        min_length=1, description="발송 예약할 검진 결과 번호. 하나 이상. 같은 번호는 한 번만 본다"
    )
    send_date: date = Field(description="발송일. 내일(KST)부터. 그날 일괄 발송한다")

    @model_validator(mode="after")
    def _check_send_date(self) -> Self:
        # 화면과 같게 내일부터 받는다
        if self.send_date <= datetime.now(KST).date():
            raise ValueError("발송일은 내일부터 고를 수 있습니다.")
        return self


class SendReservationResponse(Schema):
    checkup_result_ids: list[int] = Field(description="발송 예약한 검진 결과 번호")
    send_date: date = Field(description="발송일")


class SendStateResponse(Schema):
    id: int = Field(description="검진 결과 번호")
    send_state: FollowUpSendState = Field(description="바뀐 발송 상태")


class ClinicalEvidenceTokenResponse(Schema):
    """임상근거 보고서(이너핑크 페이지) 주소에 싣는 토큰.

    웹이 `{임상근거 보고서 주소}?at={token}&au={계정 user_key}` 를 만든다.
    """

    token: str = Field(description="토큰 (RS256 JWT, 10초). 미리보기 토큰과 같은 내용")


class PreviewTokenResponse(Schema):
    """추적관찰 보고서 미리보기(이너핑크 결과 페이지) 주소에 싣는 값.

    웹이 `{미리보기 주소}/{examineeId}?at={token}&au={계정 user_key}` 를 만든다.
    """

    token: str = Field(description="미리보기 토큰 (RS256 JWT, 10초)")
    examinee_id: str = Field(description="이너핑크에 보낸 검진 결과 키 (result_key)")
