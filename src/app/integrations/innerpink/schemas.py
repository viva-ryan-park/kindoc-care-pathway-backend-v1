"""AI 서버(이너핑크) 요청 본문. 키 이름은 AI 서버가 받는 그대로다 (snake_case)."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field


class QueueCheckupDetail(BaseModel):
    """검진 결과 값 하나."""

    small_checkup_code: str = Field(description="소분류 코드")
    small_checkup_name: str = Field(description="소분류 이름")
    middle_checkup_code: str = Field(description="중분류 코드")
    middle_checkup_name: str = Field(description="중분류 이름")
    large_checkup_code: str = Field(description="대분류 코드")
    large_checkup_name: str = Field(description="대분류 이름")
    value: str = Field(description="결과 값")
    unit: str = Field(description="단위")
    is_positive: bool | None = Field(description="정성 기준")
    male_min: float | None = Field(description="남성 정상 범위 최소")
    male_max: float | None = Field(description="남성 정상 범위 최대")
    female_min: float | None = Field(description="여성 정상 범위 최소")
    female_max: float | None = Field(description="여성 정상 범위 최대")
    basic_graph_type: int | None = Field(description="기본 그래프 종류")
    detail_graph_type: int | None = Field(description="상세 그래프 종류")
    is_warning: bool = Field(description="기준 범위를 벗어났는지")


class QueueEvaluationRange(BaseModel):
    """유소견 판정 범위 하나. 최소 이상 ~ 최대 미만이고 null 은 끝이 없다."""

    level: Literal["normal", "borderline", "abnormal"] = Field(description="판정 등급")
    male_min: float | None = Field(description="남성 최소 (이상)")
    male_max: float | None = Field(description="남성 최대 (미만)")
    female_min: float | None = Field(description="여성 최소 (이상)")
    female_max: float | None = Field(description="여성 최대 (미만)")
    keywords: list[str] = Field(description="이 등급으로 판정하는 글자. 없으면 빈 목록")


class QueueEvaluationCheckupDetail(QueueCheckupDetail):
    """유소견 판정에 쓰는 값을 붙인 검진 결과 값. 큐 등록·재등록에만 쓴다."""

    is_evaluation_use: bool = Field(
        description="유소견 판정 항목 여부. 글자로 판정하는 항목은 참이어도 판정 범위가 비어 있다"
    )
    evaluation_name: str | None = Field(description="유소견 판정용 이름. 판정 항목이 아니면 null")
    evaluation_group: str | None = Field(description="유소견 판정 분류. 없으면 null")
    evaluation_sub_group: str | None = Field(
        description="유소견 판정 중분류. 판정 항목이 아니면 null"
    )
    evaluation_ranges: list[QueueEvaluationRange] = Field(
        description="유소견 판정 범위. 범위가 없는 항목은 빈 목록"
    )


class QueueRequest(BaseModel):
    """큐 등록·재등록 본문. 값을 채우는 일은 도메인 service 가 한다."""

    examinee_id: str = Field(description="검진 결과 키 (result_key)")
    transaction_id: str = Field(description="요청 번호")
    criteria_included: Literal[True] = Field(
        default=True,
        description="결과 값에 유소견 판정 기준이 들어 있다는 표시. AI 서버는 없으면 거절한다",
    )
    user_key: str | None = Field(default=None, description="회원 키")
    name: str = Field(description="수검자 이름")
    birthday: date | None = Field(description="수검자 생년월일")
    gender: int | None = Field(description="성별. 1 남, 2 여")
    center_name: str = Field(description="검진 센터 이름")
    center_code: str = Field(description="검진 센터 코드")
    checkup_date: date = Field(description="검진일 (KST)")
    checkup_type: str = Field(description="검진 타입")
    checkup_details: list[QueueEvaluationCheckupDetail] = Field(description="결과 값")
