"""AI 서버(이너핑크) 요청 본문. 키 이름은 기존 adoc-backend 가 보내던 그대로다 (snake_case)."""

from datetime import date

from pydantic import BaseModel, Field


class QueueCheckupDetail(BaseModel):
    """검진 결과 값 하나 (기존 checkup_result.dtos.CheckupResultDetail 과 같은 키)."""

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


class QueueRequest(BaseModel):
    """큐 등록·재등록 본문. 값을 채우는 일은 도메인 service 가 한다."""

    examinee_id: str = Field(description="검진 결과 키 (result_key)")
    transaction_id: str = Field(description="요청 번호")
    user_key: str | None = Field(default=None, description="회원 키. 기존 본문의 키")
    name: str = Field(description="수검자 이름")
    birthday: date | None = Field(description="수검자 생년월일")
    gender: int | None = Field(description="성별. 1 남, 2 여")
    center_name: str = Field(description="검진 센터 이름")
    center_code: str = Field(description="검진 센터 코드")
    checkup_date: date = Field(description="검진일 (KST)")
    checkup_type: str = Field(description="검진 타입")
    checkup_details: list[QueueCheckupDetail] = Field(description="결과 값")
