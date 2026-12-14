from pydantic import Field

from app.core.pagination import PageQuery
from app.core.schemas import Schema

# 병원코드: H 뒤에 숫자. DB 칸(50자)보다 짧게 둔다.
CENTER_CODE_PATTERN = r"^H\d+$"
CENTER_CODE_MAX_LENGTH = 30
# DB 칸 길이와 같게 둔다.
_SEARCH_MAX_LENGTH = 100
_HOSPITAL_CATEGORY_CODE_MAX_LENGTH = 10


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


class CenterGroupResponse(Schema):
    id: int = Field(description="병원대분류 번호")
    name: str = Field(description="병원대분류 이름")
