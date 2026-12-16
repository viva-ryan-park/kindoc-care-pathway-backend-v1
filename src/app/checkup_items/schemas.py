from dataclasses import dataclass
from typing import Annotated

from pydantic import Field, StringConstraints

from app.core.schemas import RequestSchema, Schema

# 대분류 코드: CA 뒤에 숫자 1~8자리, 0 으로 시작하지 않는다 (2026-12-16 결정).
# 0 으로 시작하면 CA01 과 CA1 이 둘 다 생겨 코드 뒤 숫자 정렬에서 같은 자리가 된다.
LARGE_CHECKUP_CODE_PATTERN = r"^CA[1-9]\d{0,7}$"
# 중분류 코드: EX 뒤에 숫자, 규칙은 대분류와 같다.
MIDDLE_CHECKUP_CODE_PATTERN = r"^EX[1-9]\d{0,7}$"
# DB 칸 길이와 같게 둔다.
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
