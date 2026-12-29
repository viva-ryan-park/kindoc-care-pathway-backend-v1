from datetime import date

from pydantic import Field

from app.core.schemas import Schema
from app.enums.checkup_results import EvaluationLevel


class EvaluationReportTarget(Schema):
    """보고서의 수검자. 이름을 가리지 않는다."""

    name: str = Field(description="이름")
    gender: int | None = Field(description="성별. 1 남, 2 여")
    age: int | None = Field(description="검진일의 만 나이. 생년월일이 없으면 null")


class EvaluationReportCenter(Schema):
    name: str = Field(description="병원명")
    address: str = Field(description="주소")
    tel: str | None = Field(description="전화번호. 없으면 null")


class EvaluationReportEvaluation(Schema):
    """유소견 카드 하나. 정상 판정도 넣고, AI 가 판정하지 못한 항목은 넣지 않는다."""

    small_checkup_code: str = Field(description="소분류 코드")
    small_checkup_name: str = Field(description="소분류 이름")
    level: EvaluationLevel = Field(description="판정 등급")
    origin_value: str | None = Field(description="판정에 쓴 검진결과 값")
    unit: str = Field(description="소분류의 지금 단위. 없으면 빈 문자열")
    basic_graph_type: int | None = Field(
        description="결과 표시 유형. 0 텍스트, 1 음성·양성, 2~4 범위 그래프. "
        "지금 쓰는 해석 기준이 없으면 null"
    )


class EvaluationReportBodyPart(Schema):
    code: str = Field(description="신체 부위 코드")
    name: str = Field(description="신체 부위 이름")
    total_count: int = Field(description="이 부위의 검사 수")
    caution_count: int = Field(description="이 부위의 주의 검사 수")


class EvaluationReportResult(Schema):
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


class EvaluationReportResponse(Schema):
    """유소견 보고서에 넣는 값 한 벌."""

    id: int = Field(description="검진 결과 번호")
    target: EvaluationReportTarget = Field(description="수검자")
    checkup_date: date = Field(description="검진일 (KST)")
    center: EvaluationReportCenter = Field(description="검진한 병원")
    hospital_summary: str | None = Field(
        description="가장 최근의 병원 종합소견. 없거나 지웠으면 null"
    )
    evaluations: list[EvaluationReportEvaluation] = Field(
        description="유소견 카드. 대분류 코드 번호 순(CA2 < CA10), 그 안은 판정한 순서"
    )
    total_count: int = Field(description="전체 검사 수. 신체 부위가 없는 검사도 센다")
    caution_count: int = Field(description="주의 검사 수. 신체 부위가 없는 검사도 센다")
    body_parts: list[EvaluationReportBodyPart] = Field(
        description="신체 부위 전부를 화면에 보이는 순서로. 검사가 없는 부위도 0건으로 넣는다"
    )
    results: list[EvaluationReportResult] = Field(
        description="검진 결과. 대분류 코드 번호 순(CA2 < CA10), 그 안은 저장한 순서. "
        "소분류가 지워진 줄은 빠진다"
    )
