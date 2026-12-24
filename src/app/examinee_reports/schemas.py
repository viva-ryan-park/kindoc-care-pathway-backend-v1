from dataclasses import dataclass
from datetime import date, datetime

from pydantic import Field

from app.core.schemas import KstDatetime, RequestSchema, Schema
from app.enums.checkup_results import CheckupType, EndoscopyType
from app.enums.health_ages import HealthAgeOrgan


class ExamineeReportEntranceResponse(Schema):
    """본인인증하기 전에 보이는 정보. 수검자를 알 수 있는 값은 넣지 않는다."""

    center_name: str = Field(description="병원명")


class IdentityVerificationRequest(RequestSchema):
    verification_id: str = Field(
        min_length=1,
        max_length=100,
        description="포트원 인증창이 준 인증 번호 (imp_uid). "
        "로컬 통과를 켠 로컬에서는 local-match 또는 local-mismatch",
    )


class IdentityVerificationResponse(Schema):
    expires_at: KstDatetime = Field(
        description="이 시각까지 보고서를 볼 수 있다 (KST). 지나면 다시 본인인증한다"
    )


class ExamineeReportTarget(Schema):
    """보고서의 수검자. 이름은 누구에게나 가려서 준다."""

    name: str = Field(description="이름. 첫 글자와 끝 글자만 보인다")
    gender: int | None = Field(description="성별. 1 남, 2 여")
    age: int | None = Field(description="검진일의 만 나이. 생년월일이 없으면 null")


class ExamineeReportCheckup(Schema):
    center_name: str = Field(description="병원명")
    checkup_type: CheckupType = Field(description="검진 타입")
    checkup_date: date = Field(description="검진일 (KST)")


class ExamineeEndoscopyReading(Schema):
    endoscopy_type: EndoscopyType = Field(description="내시경 구분")
    name: str = Field(description="검사 이름")
    content: str = Field(description="판독문. 입력한 결과 값 그대로다")


class ExamineeReportItem(Schema):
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
    # 두 칸이 없던 때 저장한 보고서도 열리게 기본값을 둔다
    precaution: str = Field(default="", description="주의사항. 없으면 빈 문자열")
    target_gender: int | None = Field(
        default=None,
        description="검사 대상 성별. 1 남, 2 여, 3 공통. 소분류가 지워졌거나 정하지 않았으면 null",
    )
    sources: list[str] = Field(description="참고 출처. 없으면 빈 목록")


class ExamineeReportGroup(Schema):
    """대분류·중분류 하나와 그 검사 항목들. 저장한 순서다."""

    large_checkup_code: str = Field(description="대분류 코드. 소분류가 지워졌으면 빈 문자열")
    large_checkup_name: str = Field(description="대분류 이름")
    middle_checkup_code: str = Field(description="중분류 코드. 소분류가 지워졌으면 빈 문자열")
    middle_checkup_name: str = Field(description="중분류 이름")
    items: list[ExamineeReportItem] = Field(description="검사 항목")


class ExamineeReportHealthAge(Schema):
    organ: HealthAgeOrgan = Field(description="부위")
    health_age: float = Field(description="건강나이 (세)")
    peer_rank: int | None = Field(
        description="또래 순위. 상위 몇 %인지 1~100. 순위표가 없으면 null"
    )
    best_age_difference: int | None = Field(
        description="또래 1위의 건강나이에서 실제 나이를 뺀 값 (세). 순위표가 없으면 null"
    )


class ExamineeReportResponse(Schema):
    """수검자가 보는 추적관찰 보고서 한 벌. 가장 최근에 발송성공한 시점의 내용이다.

    sent_follow_up_reports 에 저장한 보고서를 그대로 읽는다. 추적관찰 보고서 조회 응답과
    같은 칸이고 검진 결과 번호만 뺀다.
    """

    sent_at: KstDatetime = Field(description="이 보고서를 발송한 시각 (KST)")
    expires_at: KstDatetime = Field(
        description="이 시각까지 볼 수 있다 (KST). 지나면 다시 본인인증한다"
    )

    target: ExamineeReportTarget = Field(description="수검자")
    checkup: ExamineeReportCheckup = Field(description="검진 정보")
    hospital_summary: str | None = Field(
        description="병원 소견. 가장 최근의 병원 원래 소견, 없거나 지웠으면 null"
    )
    endoscopy_readings: list[ExamineeEndoscopyReading] = Field(
        description="내시경 판독문. 값이 있는 것만, 저장한 순서다. 검사 항목에도 그대로 있다"
    )
    health_ages: list[ExamineeReportHealthAge] = Field(
        description="부위별 건강나이. 받지 못한 부위는 빠진다"
    )
    result_groups: list[ExamineeReportGroup] = Field(description="중분류별 검사 항목")


@dataclass(frozen=True)
class ExamineeSession:
    """본인인증을 마친 상태. 토큰은 쿠키로만 내보낸다."""

    report_key: str
    token: str
    expires_at: datetime
    max_age_seconds: int
