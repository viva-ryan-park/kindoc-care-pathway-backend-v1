from dataclasses import dataclass
from typing import Annotated

from pydantic import Field, StringConstraints

from app.core.schemas import RequestSchema, Schema
from app.enums.checkup_items import SmallCheckupValueType

# 대분류 코드: CA 뒤에 숫자 1~8자리, 0 으로 시작하지 않는다 (2026-12-16 결정).
# 0 으로 시작하면 CA01 과 CA1 이 둘 다 생겨 코드 뒤 숫자 정렬에서 같은 자리가 된다.
LARGE_CHECKUP_CODE_PATTERN = r"^CA[1-9]\d{0,7}$"
# 중분류 코드: EX 뒤에 숫자, 규칙은 대분류와 같다.
MIDDLE_CHECKUP_CODE_PATTERN = r"^EX[1-9]\d{0,7}$"
# 소분류 코드: CH 뒤에 숫자, 규칙은 대분류와 같다.
SMALL_CHECKUP_CODE_PATTERN = r"^CH[1-9]\d{0,7}$"
# DB 칸 길이와 같게 둔다.
_SMALL_CHECKUP_NAME_MAX_LENGTH = 50
_SMALL_CHECKUP_UNIT_MAX_LENGTH = 30
_SEARCH_MAX_LENGTH = 30
_LARGE_CHECKUP_NAME_MAX_LENGTH = 30
_MIDDLE_CHECKUP_NAME_MAX_LENGTH = 30

# 등록·수정 요청의 문자 칸: 앞뒤 공백을 지우고, 지운 뒤 비어 있으면 거절한다.
_LargeCheckupCode = Annotated[
    str, StringConstraints(strip_whitespace=True, pattern=LARGE_CHECKUP_CODE_PATTERN)
]
_MiddleCheckupCode = Annotated[
    str, StringConstraints(strip_whitespace=True, pattern=MIDDLE_CHECKUP_CODE_PATTERN)
]
_MiddleCheckupName = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=_MIDDLE_CHECKUP_NAME_MAX_LENGTH
    ),
]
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
_LargeCheckupName = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=_LARGE_CHECKUP_NAME_MAX_LENGTH
    ),
]


class MiddleCheckupTreeItem(Schema):
    id: int = Field(description="중분류 번호")
    code: str = Field(description="중분류 코드 (EX 뒤에 숫자)")
    name: str = Field(description="중분류 이름")


class LargeCheckupTreeQuery(RequestSchema):
    """분류 트리뷰 검색 조건 (쿼리 파라미터). 모두 선택."""

    search: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=_SEARCH_MAX_LENGTH)]
        | None
    ) = Field(
        default=None,
        description=(
            "대분류·중분류의 이름 또는 코드에 이 글자가 들어간 것만"
            " (대소문자 무시, 띄어쓰기는 그대로)."
            " 대분류가 맞으면 그 아래 중분류를 모두, 중분류만 맞으면 맞는 중분류만 준다."
            " 비어 있으면 모두"
        ),
    )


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


class LargeCheckupTreeItem(Schema):
    """분류 나무의 대분류 하나와 그 아래 중분류."""

    id: int = Field(description="대분류 번호")
    code: str = Field(description="대분류 코드 (CA 뒤에 숫자)")
    name: str = Field(description="대분류 이름")
    middle_checkups: list[MiddleCheckupTreeItem] = Field(
        description="하위 중분류. 코드 뒤 숫자 순서. 없으면 빈 목록"
    )


class LargeCheckupResponse(Schema):
    id: int = Field(description="대분류 번호")
    code: str = Field(description="대분류 코드 (CA 뒤에 숫자)")
    name: str = Field(description="대분류 이름")


class LargeCheckupCreateRequest(RequestSchema):
    """대분류 등록."""

    code: _LargeCheckupCode = Field(
        description="대분류 코드. CA 뒤에 숫자 1~8자리, 0 으로 시작하지 않는다 (예: CA36)"
    )
    name: _LargeCheckupName = Field(description="대분류 이름 (30자 이하)")


class LargeCheckupUpdateRequest(RequestSchema):
    """대분류 수정. 코드는 바꿀 수 없다. 보낸 칸만 바꾼다."""

    name: _LargeCheckupName | None = Field(default=None, description="대분류 이름 (30자 이하)")


@dataclass(frozen=True)
class LargeCheckupCreateData:
    """service → repository 전달용."""

    code: str
    name: str


class MiddleCheckupResponse(Schema):
    id: int = Field(description="중분류 번호")
    code: str = Field(description="중분류 코드 (EX 뒤에 숫자)")
    name: str = Field(description="중분류 이름")
    large_checkup_id: int = Field(description="상위 대분류 번호")


class MiddleCheckupCreateRequest(RequestSchema):
    """중분류 등록."""

    code: _MiddleCheckupCode = Field(
        description="중분류 코드. EX 뒤에 숫자 1~8자리, 0 으로 시작하지 않는다 (예: EX159)"
    )
    name: _MiddleCheckupName = Field(description="중분류 이름 (30자 이하)")
    large_checkup_id: int = Field(description="상위 대분류 번호")


class MiddleCheckupUpdateRequest(RequestSchema):
    """중분류 수정. 코드는 바꿀 수 없다. 보낸 칸만 바꾼다."""

    name: _MiddleCheckupName | None = Field(default=None, description="중분류 이름 (30자 이하)")
    large_checkup_id: int | None = Field(
        default=None, description="옮길 대분류 번호. 옮기면 하위 소분류의 대분류도 함께 바뀐다"
    )


@dataclass(frozen=True)
class MiddleCheckupCreateData:
    """service → repository 전달용."""

    code: str
    name: str
    large_checkup_id: int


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
