from dataclasses import dataclass
from typing import Annotated, Self

from pydantic import Field, StringConstraints, model_validator

from app.core.pagination import PageQuery
from app.core.schemas import RequestSchema, Schema
from app.enums.checkup_centers import CenterAccessScope

# 병원코드: H 뒤에 숫자. DB 칸(50자)보다 짧게 둔다.
CENTER_CODE_PATTERN = r"^H\d+$"
CENTER_CODE_MAX_LENGTH = 30
# DB 칸 길이와 같게 둔다.
_SEARCH_MAX_LENGTH = 100
_HOSPITAL_CATEGORY_CODE_MAX_LENGTH = 10
_HOSPITAL_CATEGORY_NAME_MAX_LENGTH = 10
_CENTER_NAME_MAX_LENGTH = 100
_TEL_MAX_LENGTH = 20
_ADDRESS_MAX_LENGTH = 300
_GROUP_NAME_MAX_LENGTH = 100

# 등록·수정 요청의 문자 칸: 앞뒤 공백을 지우고, 지운 뒤 비어 있으면 거절한다.
_CenterCode = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, pattern=CENTER_CODE_PATTERN, max_length=CENTER_CODE_MAX_LENGTH
    ),
]
_CenterName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=_CENTER_NAME_MAX_LENGTH)
]
_HospitalCategoryName = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=_HOSPITAL_CATEGORY_NAME_MAX_LENGTH
    ),
]
_Tel = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=_TEL_MAX_LENGTH)
]
_Address = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=_ADDRESS_MAX_LENGTH)
]
# 병원대분류가 없으면 빈 이름이 올 수 있어 빈 값은 isGroup 과 함께 본다.
_GroupName = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=_GROUP_NAME_MAX_LENGTH)
]
_GROUP_NAME_REQUIRED_MESSAGE = "병원대분류가 있으면 이름을 입력해야 합니다."
_GROUP_SCOPE_WITHOUT_GROUP_MESSAGE = "병원대분류가 없으면 같은 그룹 범위를 고를 수 없습니다."
_ACCESS_SCOPE_DESCRIPTION = (
    "병원 담당자의 데이터 접근 범위. CENTER 는 자기 센터만, "
    "CENTER_GROUP 은 같은 병원대분류의 센터까지"
)


class CheckupCenterListQuery(PageQuery):
    """센터 목록 검색 조건과 페이지 (쿼리 파라미터). 모두 선택."""

    search: str | None = Field(
        default=None,
        max_length=_SEARCH_MAX_LENGTH,
        description="병원명 또는 연락처에 이 글자가 들어간 센터만",
    )
    category: str | None = Field(
        default=None,
        max_length=_HOSPITAL_CATEGORY_CODE_MAX_LENGTH,
        description="이 병원카테고리 코드(예: HC2)의 센터만",
    )
    is_operation: bool | None = Field(default=None, description="이 운영 여부의 센터만")
    group_id: int | None = Field(default=None, description="이 병원대분류의 센터만")


class CheckupCenterListItem(Schema):
    """센터 목록의 한 줄. 칸 이름은 기존 관리자 API 와 같다."""

    id: int = Field(description="센터 번호")
    name: str = Field(description="병원명")
    code: str = Field(description="병원코드")
    category: str = Field(description="병원카테고리 이름")
    tel: str = Field(description="연락처")
    address: str = Field(description="주소")
    group_name: str = Field(description="병원대분류 이름. 없으면 빈 문자열")
    is_operation: bool = Field(description="운영 여부")
    access_scope: CenterAccessScope = Field(description=_ACCESS_SCOPE_DESCRIPTION)


class AccessibleCenterItem(Schema):
    """내가 볼 수 있는 센터 한 줄. 병원 필터·등록 화면의 선택지."""

    id: int = Field(description="센터 번호")
    code: str = Field(description="병원코드")
    name: str = Field(description="병원명")
    is_operation: bool = Field(description="운영 여부. 병원 담당자는 운영 센터만 받아 늘 true")


class CheckupCenterResponse(Schema):
    """센터 상세. 칸 이름은 기존 관리자 API 와 같다."""

    id: int = Field(description="센터 번호")
    name: str = Field(description="병원명")
    code: str = Field(description="병원코드")
    category: str = Field(description="병원카테고리 이름")
    tel: str = Field(description="연락처")
    address: str = Field(description="주소")
    is_group: bool = Field(description="병원대분류가 있는지")
    group_name: str = Field(description="병원대분류 이름. 없으면 빈 문자열")
    is_operation: bool = Field(description="운영 여부")
    access_scope: CenterAccessScope = Field(description=_ACCESS_SCOPE_DESCRIPTION)


class CenterGroupResponse(Schema):
    id: int = Field(description="병원대분류 번호")
    name: str = Field(description="병원대분류 이름")


class CheckupCenterCreateRequest(RequestSchema):
    """센터 등록. 병원대분류는 이름으로 찾고 없으면 만든다."""

    name: _CenterName = Field(description="병원명")
    code: _CenterCode = Field(description="병원코드 (H 뒤에 숫자, 30자 이하)")
    category: _HospitalCategoryName = Field(description="병원카테고리 이름 (예: 종합병원)")
    tel: _Tel = Field(description="연락처")
    address: _Address = Field(description="주소")
    is_group: bool = Field(description="병원대분류가 있는지")
    group_name: _GroupName | None = Field(
        default=None,
        description="병원대분류 이름. isGroup 이 참이면 필수, "
        "거짓이면 생략할 수 있고 보내도 쓰지 않는다",
    )
    is_operation: bool = Field(default=True, description="운영 여부")
    access_scope: CenterAccessScope = Field(description=_ACCESS_SCOPE_DESCRIPTION)

    @model_validator(mode="after")
    def _check_group(self) -> Self:
        _check_group_fields(self.is_group, self.group_name, self.access_scope)
        return self


class CheckupCenterUpdateRequest(RequestSchema):
    """센터 수정. 모든 칸을 받아 통째로 바꾼다. 병원코드는 등록 때만 정하고 바꾸지 않는다."""

    name: _CenterName = Field(description="병원명")
    category: _HospitalCategoryName = Field(description="병원카테고리 이름 (예: 종합병원)")
    tel: _Tel = Field(description="연락처")
    address: _Address = Field(description="주소")
    is_group: bool = Field(description="병원대분류가 있는지")
    group_name: _GroupName | None = Field(
        default=None,
        description="병원대분류 이름. isGroup 이 참이면 필수, "
        "거짓이면 생략할 수 있고 보내도 쓰지 않는다",
    )
    is_operation: bool = Field(description="운영 여부")
    access_scope: CenterAccessScope = Field(description=_ACCESS_SCOPE_DESCRIPTION)

    @model_validator(mode="after")
    def _check_group(self) -> Self:
        _check_group_fields(self.is_group, self.group_name, self.access_scope)
        return self


def _check_group_fields(
    is_group: bool, group_name: str | None, access_scope: CenterAccessScope
) -> None:
    """등록·수정 공통 검사. 틀리면 400 VALIDATION_ERROR."""
    # 기존과 같이 병원대분류가 있는데 이름이 비어 있으면 거절한다.
    if is_group and not group_name:
        raise ValueError(_GROUP_NAME_REQUIRED_MESSAGE)
    # 같은 그룹 범위는 병원대분류로 센터를 묶으므로 병원대분류가 있어야 한다.
    if access_scope == CenterAccessScope.CENTER_GROUP and not is_group:
        raise ValueError(_GROUP_SCOPE_WITHOUT_GROUP_MESSAGE)


@dataclass(frozen=True)
class CheckupCenterCreateData:
    """service → repository 전달용."""

    code: str
    name_kor: str
    hospital_category_id: int
    tel: str
    address_full: str
    group_id: int | None
    is_operation: bool
    access_scope: CenterAccessScope
