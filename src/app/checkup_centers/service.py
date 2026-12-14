from fastapi_pagination import Page

from app.checkup_centers.exceptions import (
    CenterCodeDuplicatedError,
    CheckupCenterNotFoundError,
    HospitalCategoryNotFoundError,
)
from app.checkup_centers.repository import CheckupCenterRepository
from app.checkup_centers.schemas import (
    CenterGroupResponse,
    CheckupCenterListItem,
    CheckupCenterListQuery,
    CheckupCenterResponse,
)
from app.core.pagination import PageParams
from app.core.responses import PageData, PageResponse
from app.db.models import CheckupCenter


class CheckupCenterService:
    def __init__(self, repository: CheckupCenterRepository) -> None:
        self.repository = repository

    async def list_checkup_centers(
        self, query: CheckupCenterListQuery, params: PageParams
    ) -> PageResponse[CheckupCenterListItem]:
        """센터 목록. 없는 병원카테고리 코드로 거르면 HospitalCategoryNotFoundError (404)."""
        hospital_category_id = None
        if query.category is not None:
            hospital_category = await self.repository.get_hospital_category_by_code(query.category)
            if hospital_category is None:
                raise HospitalCategoryNotFoundError()
            hospital_category_id = hospital_category.id
        page = await self.repository.find_checkup_centers_paged(
            params,
            search=query.search,
            hospital_category_id=hospital_category_id,
            is_operation=query.is_operation,
            group_id=query.group_id,
        )
        return _to_list_page(page)

    async def get_checkup_center(self, center_id: int) -> CheckupCenterResponse:
        center = await self.repository.get_checkup_center(center_id)
        if center is None:
            raise CheckupCenterNotFoundError()
        return CheckupCenterResponse(
            id=center.id,
            name=center.name_kor,
            code=center.code,
            category=center.hospital_category.name,
            tel=center.tel,
            address=center.address_full,
            is_group=center.group is not None,
            group_name=_group_name(center),
            is_operation=center.is_operation,
        )

    async def ensure_center_code_available(self, code: str) -> None:
        """새 센터에 쓸 수 있는 병원코드인지 확인한다.

        이미 있으면 CenterCodeDuplicatedError (409).
        """
        if await self.repository.exists_checkup_center_code(code):
            raise CenterCodeDuplicatedError()

    async def list_center_groups(self) -> list[CenterGroupResponse]:
        groups = await self.repository.find_center_groups()
        return [CenterGroupResponse(id=group.id, name=group.group_name) for group in groups]


def _group_name(center: CheckupCenter) -> str:
    # 기존 관리자 API 와 같이 병원대분류가 없으면 빈 문자열.
    return center.group.group_name if center.group is not None else ""


def _to_list_page(page: Page[CheckupCenter]) -> PageResponse[CheckupCenterListItem]:
    # 응답 칸 이름이 모델 칸 이름과 달라(name_kor → name 등) to_page_response 대신 직접 바꾼다.
    return PageResponse[CheckupCenterListItem](
        items=[
            CheckupCenterListItem(
                id=center.id,
                name=center.name_kor,
                code=center.code,
                category=center.hospital_category.name,
                tel=center.tel,
                address=center.address_full,
                group_name=_group_name(center),
                is_operation=center.is_operation,
            )
            for center in page.items
        ],
        page_data=PageData(page=page.page, pages=page.pages, size=page.size, total=page.total or 0),
    )
