from dataclasses import dataclass
from datetime import date, datetime

from pydantic import Field

from app.core.schemas import KstDatetime, RequestSchema, Schema
from app.enums.checkup_results import CheckupType, EndoscopyType, EvaluationLevel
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
    """보고서의 수검자. 이름을 가리지 않는다."""

    name: str = Field(description="이름")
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
    precaution: str = Field(description="주의사항. 없으면 빈 문자열")
    target_gender: int | None = Field(
        description="검사 대상 성별. 1 남, 2 여, 3 공통. 소분류가 지워졌거나 정하지 않았으면 null"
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
    """수검자가 보는 추적관찰 보고서 한 벌. 지금 저장된 값이다.

    추적관찰 보고서 조회 응답과 같은 칸이고 검진 결과 번호만 뺀다.
    """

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


class ExamineeEvaluationReportCenter(Schema):
    name: str = Field(description="병원명")
    address: str = Field(description="주소")
    tel: str | None = Field(description="전화번호. 없으면 null")


class ExamineeEvaluationReportGuide(Schema):
    required_text: str = Field(description="필수 안내")
    additional_text: str | None = Field(description="추가 안내. 없으면 null")


class ExamineeEvaluationReportEvaluation(Schema):
    """유소견 카드 하나. 의료진이 검토 완료한 판정만 넣는다. 정상 판정도 넣고 확인불가는 뺀다."""

    small_checkup_code: str = Field(description="소분류 코드")
    small_checkup_name: str = Field(description="소분류 이름")
    level: EvaluationLevel = Field(description="검토 완료한 판정 등급")
    cycle_months: int | None = Field(
        description="추적 주기(개월). 0 은 즉시. 발송일을 직접 지정해도 주기는 그대로다. "
        "저장한 주기도 기준 주기도 없으면 null"
    )
    guide: ExamineeEvaluationReportGuide | None = Field(
        description="방문 전 안내. 저장한 안내도 기본 문구도 없으면 null"
    )
    origin_value: str | None = Field(description="판정에 쓴 검진결과 값")
    unit: str = Field(description="소분류의 지금 단위. 없으면 빈 문자열")
    basic_graph_type: int | None = Field(
        description="결과 표시 유형. 0 텍스트, 1 음성·양성, 2~4 범위 그래프. "
        "지금 쓰는 해석 기준이 없으면 null"
    )


class ExamineeEvaluationReportBodyPart(Schema):
    code: str = Field(description="신체 부위 코드")
    name: str = Field(description="신체 부위 이름")
    total_count: int = Field(description="이 부위의 검사 수")
    caution_count: int = Field(description="이 부위의 주의 검사 수")


class ExamineeEvaluationReportResult(Schema):
    """검진 결과의 검사 하나. 정상 범위와 표시 유형은 저장할 때 연결한 해석 기준의 값이다."""

    small_checkup_code: str = Field(description="소분류 코드")
    small_checkup_name: str = Field(description="소분류 이름")
    body_part_code: str | None = Field(description="신체 부위 코드. 정하지 않은 검사는 null")
    large_checkup_code: str = Field(description="대분류 코드")
    large_checkup_name: str = Field(description="대분류 이름")
    value: str = Field(description="결과 값")
    unit: str = Field(description="저장 당시 단위. 없으면 빈 문자열")
    normal_min: float | None = Field(
        description="수검자 성별의 정상 범위 하한 (이상). 하한이나 해석 기준이 없으면 null"
    )
    normal_max: float | None = Field(
        description="수검자 성별의 정상 범위 상한 (이하). 상한이나 해석 기준이 없으면 null"
    )
    reference: str = Field(description="정상 범위 출처. 없으면 빈 문자열")
    basic_graph_type: int | None = Field(
        description="결과 표시 유형. 0 텍스트, 1 음성·양성, 2~4 범위 그래프. "
        "해석 기준이 없으면 null"
    )
    is_caution: bool | None = Field(
        description="주의 여부. 저장할 때 계산한 값이다. "
        "텍스트 결과(표시 유형 0)이거나 해석 기준이 없으면 판별하지 않아 null"
    )


class ExamineeEvaluationReportResponse(Schema):
    """수검자가 보는 유소견 보고서 한 벌. 지금 저장된 값이다.

    유소견 보고서 조회 응답과 같은 칸이고 검진 결과 번호만 뺀다.
    """

    expires_at: KstDatetime = Field(
        description="이 시각까지 볼 수 있다 (KST). 지나면 다시 본인인증한다"
    )
    target: ExamineeReportTarget = Field(description="수검자")
    checkup_date: date = Field(description="검진일 (KST)")
    center: ExamineeEvaluationReportCenter = Field(description="검진한 병원")
    hospital_summary: str | None = Field(
        description="가장 최근의 병원 종합소견. 없거나 지웠으면 null"
    )
    evaluations: list[ExamineeEvaluationReportEvaluation] = Field(
        description="유소견 카드. 질환의심, 경계, 정상 순이고 그 안은 추적 주기가 짧은 순. "
        "주기를 모르면 같은 등급의 맨 뒤, 주기가 같으면 유소견 상세와 같은 순서. "
        "분류가 끝나지 않았거나 검토 완료한 검사가 없으면 빈 목록"
    )
    total_count: int = Field(description="전체 검사 수. 신체 부위가 없는 검사도 센다")
    caution_count: int = Field(description="주의 검사 수. 신체 부위가 없는 검사도 센다")
    body_parts: list[ExamineeEvaluationReportBodyPart] = Field(
        description="신체 부위 전부를 화면에 보이는 순서로. 검사가 없는 부위도 0건으로 넣는다"
    )
    results: list[ExamineeEvaluationReportResult] = Field(
        description="검진 결과. 대분류 코드 번호 순(CA2 < CA10), 그 안은 저장한 순서. "
        "소분류가 지워진 줄은 빠진다"
    )


@dataclass(frozen=True)
class ExamineeSession:
    """본인인증을 마친 상태. 토큰은 쿠키로만 내보낸다."""

    report_key: str
    token: str
    expires_at: datetime
    max_age_seconds: int
