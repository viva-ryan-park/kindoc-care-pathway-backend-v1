from dataclasses import dataclass
from typing import Annotated

from pydantic import Field, StringConstraints

from app.core.schemas import KstDatetime, RequestSchema, Schema
from app.enums.checkup_items import SmallCheckupValueType
from app.enums.checkup_results import EvaluationLevel

# 소분류 코드: CH 뒤에 숫자, 규칙은 대분류 코드(checkup_items)와 같다.
SMALL_CHECKUP_CODE_PATTERN = r"^CH[1-9]\d{0,7}$"
# DB 칸 길이와 같게 둔다.
_SMALL_CHECKUP_NAME_MAX_LENGTH = 50
_SMALL_CHECKUP_UNIT_MAX_LENGTH = 30
_SEARCH_MAX_LENGTH = 30

# 등록·수정 요청의 문자 칸: 앞뒤 공백을 지우고, 지운 뒤 비어 있으면 거절한다.
_SmallCheckupCode = Annotated[
    str, StringConstraints(strip_whitespace=True, pattern=SMALL_CHECKUP_CODE_PATTERN)
]
_SmallCheckupName = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=_SMALL_CHECKUP_NAME_MAX_LENGTH
    ),
]
# 단위는 없을 수 있다. 없으면 빈 문자열로 저장한다.
_SmallCheckupUnit = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=_SMALL_CHECKUP_UNIT_MAX_LENGTH)
]


# 해석 기준 값. JSON 의 NaN·Infinity 는 DB 에 넣을 수 없어 거절한다.
_CriteriaValue = Annotated[float, Field(allow_inf_nan=False)]
# 해석 기준을 바꾼 사유. DB 칸과 감사 기록 reason 칸 길이(255)와 같게 둔다.
_CRITERIA_REASON_MAX_LENGTH = 255
_CriteriaReason = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=_CRITERIA_REASON_MAX_LENGTH),
]


class SmallCheckupListQuery(RequestSchema):
    """소분류 목록 검색 조건 (쿼리 파라미터). 모두 선택이고 모두 AND 로 건다."""

    large_checkup_id: int | None = Field(default=None, description="이 대분류의 소분류만")
    middle_checkup_id: int | None = Field(
        default=None,
        description="이 중분류의 소분류만. largeCheckupId 와 함께 오면 둘 다 맞는 것만",
    )
    search: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=_SEARCH_MAX_LENGTH)]
        | None
    ) = Field(
        default=None,
        description=(
            "검사 이름 또는 CH 코드에 이 글자가 들어간 것만"
            " (대소문자 무시, 띄어쓰기는 그대로). 비어 있으면 모두"
        ),
    )
    is_active: bool | None = Field(default=None, description="사용 여부")
    is_result_use: bool | None = Field(default=None, description="결과 입력 대상 여부")
    is_evaluation_use: bool | None = Field(default=None, description="판정 항목 여부")


class SmallCheckupMiddleSummary(Schema):
    id: int = Field(description="중분류 번호")
    name: str = Field(description="중분류 이름")


class SmallCheckupListItem(Schema):
    """소분류 목록의 한 줄."""

    id: int = Field(description="소분류 번호")
    code: str = Field(description="검사 코드 (CH 뒤에 숫자)")
    name: str = Field(description="검사 이름")
    middle_checkup: SmallCheckupMiddleSummary = Field(description="중분류")
    unit: str = Field(description="측정 단위. 없으면 빈 문자열")
    is_result_use: bool = Field(description="결과 입력 대상 여부")
    is_evaluation_use: bool = Field(description="판정 항목 여부. 참이면 화면에서 바꿀 수 없다")
    is_active: bool = Field(description="사용 여부")


class CheckupCategorySummary(Schema):
    id: int = Field(description="분류 번호")
    code: str = Field(description="분류 코드")
    name: str = Field(description="분류 이름")


class SmallCheckupCriteriaResponse(Schema):
    """지금 쓰는 해석 기준."""

    male_min: float | None = Field(description="남성 정상 범위 최소")
    male_max: float | None = Field(description="남성 정상 범위 최대")
    female_min: float | None = Field(description="여성 정상 범위 최소")
    female_max: float | None = Field(description="여성 정상 범위 최대")
    graph_male_min: float | None = Field(description="남성 그래프 범위 최소")
    graph_male_max: float | None = Field(description="남성 그래프 범위 최대")
    graph_female_min: float | None = Field(description="여성 그래프 범위 최소")
    graph_female_max: float | None = Field(description="여성 그래프 범위 최대")
    basic_graph_type: int = Field(description="기본 그래프 종류")
    detail_graph_type: int = Field(
        description="판정 방식. 1 min 이상 정상, 2 max 이하 정상, 3 min~max 정상, 5 정성"
    )
    is_positive: bool | None = Field(
        description="정성 기준. 거짓이면 음성이 정상, 참이면 양성이 정상, 없으면 판정 안 함"
    )


class SmallCheckupCriteriaHistoryItem(Schema):
    """해석 기준 변경 이력 한 줄. 기준 값은 그때 바꾼 값 11칸 전체다.

    이전 값은 붙이지 않는다. 바로 아래 줄(바로 전 기준)과 비교한다.
    """

    id: int = Field(description="기준 번호")
    changed_at: KstDatetime = Field(description="바꾼 시각 (그 기준이 생긴 시각)")
    account_name: str | None = Field(
        description="바꾼 관리자 이름. 마이그레이션으로 넣은 기준처럼 없으면 null"
    )
    reason: str | None = Field(description="바꾼 사유. 마이그레이션으로 넣은 기준처럼 없으면 null")
    is_active: bool = Field(description="지금 쓰는 기준인지")
    male_min: float | None = Field(description="남성 정상 범위 최소")
    male_max: float | None = Field(description="남성 정상 범위 최대")
    female_min: float | None = Field(description="여성 정상 범위 최소")
    female_max: float | None = Field(description="여성 정상 범위 최대")
    graph_male_min: float | None = Field(description="남성 그래프 범위 최소")
    graph_male_max: float | None = Field(description="남성 그래프 범위 최대")
    graph_female_min: float | None = Field(description="여성 그래프 범위 최소")
    graph_female_max: float | None = Field(description="여성 그래프 범위 최대")
    basic_graph_type: int = Field(description="기본 그래프 종류")
    detail_graph_type: int = Field(
        description="판정 방식. 1 min 이상 정상, 2 max 이하 정상, 3 min~max 정상, 5 정성"
    )
    is_positive: bool | None = Field(
        description="정성 기준. 거짓이면 음성이 정상, 참이면 양성이 정상, 없으면 판정 안 함"
    )


class SmallCheckupCriteriaUpdateRequest(RequestSchema):
    """해석 기준 바꾸기. 11칸을 모두 보낸다 (값이 없는 칸은 null). 사유는 필수다.

    판정 방식과 기본 그래프 종류는 정해진 짝만 쓰고, 최소가 최대보다 크면 안 된다
    (둘 다 서비스에서 422 로 막는다).
    """

    male_min: _CriteriaValue | None = Field(description="남성 정상 범위 최소")
    male_max: _CriteriaValue | None = Field(description="남성 정상 범위 최대")
    female_min: _CriteriaValue | None = Field(description="여성 정상 범위 최소")
    female_max: _CriteriaValue | None = Field(description="여성 정상 범위 최대")
    graph_male_min: _CriteriaValue | None = Field(description="남성 그래프 범위 최소")
    graph_male_max: _CriteriaValue | None = Field(description="남성 그래프 범위 최대")
    graph_female_min: _CriteriaValue | None = Field(description="여성 그래프 범위 최소")
    graph_female_max: _CriteriaValue | None = Field(description="여성 그래프 범위 최대")
    basic_graph_type: int = Field(
        description="기본 그래프 종류. 판정 방식 1→3, 2→4, 3→2, 5→0 으로만 쓴다"
    )
    detail_graph_type: int = Field(
        description="판정 방식. 1 min 이상 정상, 2 max 이하 정상, 3 min~max 정상, 5 정성"
    )
    is_positive: bool | None = Field(
        description="정성 기준. 거짓이면 음성이 정상, 참이면 양성이 정상, 없으면 판정 안 함"
    )
    reason: _CriteriaReason = Field(description="기준을 바꾼 사유 (앞뒤 공백을 지우고 1~255자)")


class SmallCheckupEvaluationRangeItem(Schema):
    """유소견 판정 범위 하나. 최소 이상 ~ 최대 미만이다. 해석 기준의 정상 범위와 다른 값이다."""

    level: EvaluationLevel = Field(description="판정 등급. LOW 정상, MEDIUM 경계, HIGH 질환의심")
    male_min: float | None = Field(description="남성 최소 (이상). 끝이 없으면 null")
    male_max: float | None = Field(description="남성 최대 (미만). 끝이 없으면 null")
    female_min: float | None = Field(description="여성 최소 (이상). 끝이 없으면 null")
    female_max: float | None = Field(description="여성 최대 (미만). 끝이 없으면 null")
    keywords: list[str] = Field(
        description="이 등급으로 판정하는 글자. 최소·최대가 모두 null 이면 글자로만 판정한다"
    )


class SmallCheckupResponse(Schema):
    """소분류 상세. 등록·수정 응답도 같다."""

    id: int = Field(description="소분류 번호")
    code: str = Field(description="검사 코드 (CH 뒤에 숫자)")
    name: str = Field(description="검사 이름")
    large_checkup: CheckupCategorySummary = Field(description="대분류")
    middle_checkup: CheckupCategorySummary = Field(description="중분류")
    unit: str = Field(description="측정 단위. 없으면 빈 문자열")
    value_type: SmallCheckupValueType = Field(description="결과값 허용 형식")
    is_active: bool = Field(description="사용 여부")
    is_result_use: bool = Field(description="결과 입력 대상 여부")
    is_evaluation_use: bool = Field(
        description="판정 항목 여부. 참이면 분류 말고는 바꿀 수 없다 (마이그레이션으로만 정함)"
    )
    criteria: SmallCheckupCriteriaResponse | None = Field(
        description="지금 쓰는 해석 기준. 아직 없으면 null"
    )
    evaluation_ranges: list[SmallCheckupEvaluationRangeItem] = Field(
        description=(
            "유소견 판정 범위. 정상·경계·질환의심 순서이고 같은 등급은 낮은 범위가 먼저다."
            " 범위가 없으면 빈 목록. 마이그레이션으로만 바꾼다"
        )
    )


class SmallCheckupCreateRequest(RequestSchema):
    """소분류 등록. 받지 않는 칸은 기본값으로 저장하고, 판정 항목이 아닌 것으로 만든다."""

    code: _SmallCheckupCode = Field(
        description="검사 코드. CH 뒤에 숫자 1~8자리, 0 으로 시작하지 않는다 (예: CH760)"
    )
    name: _SmallCheckupName = Field(description="검사 이름 (50자 이하)")
    middle_checkup_id: int = Field(description="중분류 번호. 대분류는 이 중분류의 대분류로 정한다")
    unit: _SmallCheckupUnit = Field(default="", description="측정 단위 (30자 이하). 없으면 빈 값")
    value_type: SmallCheckupValueType = Field(
        default=SmallCheckupValueType.STRING, description="결과값 허용 형식"
    )
    is_active: bool = Field(default=True, description="사용 여부")
    is_result_use: bool = Field(default=True, description="결과 입력 대상 여부")


class SmallCheckupUpdateRequest(RequestSchema):
    """소분류 수정. 코드는 바꿀 수 없다. 보낸 칸만 바꾼다.

    판정 항목은 middleCheckupId 말고 다른 칸을 지금 값과 다르게 보내면 거절한다.
    """

    name: _SmallCheckupName | None = Field(default=None, description="검사 이름 (50자 이하)")
    middle_checkup_id: int | None = Field(
        default=None, description="옮길 중분류 번호. 대분류도 그 중분류의 대분류로 바뀐다"
    )
    unit: _SmallCheckupUnit | None = Field(default=None, description="측정 단위 (30자 이하)")
    value_type: SmallCheckupValueType | None = Field(default=None, description="결과값 허용 형식")
    is_active: bool | None = Field(default=None, description="사용 여부")
    is_result_use: bool | None = Field(default=None, description="결과 입력 대상 여부")


@dataclass(frozen=True)
class SmallCheckupCreateData:
    """service → repository 전달용."""

    code: str
    name: str
    large_checkup_id: int
    middle_checkup_id: int
    unit: str
    value_type: SmallCheckupValueType
    is_active: bool
    is_result_use: bool
