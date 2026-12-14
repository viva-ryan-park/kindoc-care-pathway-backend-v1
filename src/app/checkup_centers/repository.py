from fastapi_pagination import Page
from tortoise.expressions import Q

from app.core.pagination import PageQuery, paginate
from app.db.models import CenterGroup, CheckupCenter, HospitalCategory


class CheckupCenterRepository:
    async def get_checkup_center(self, center_id: int) -> CheckupCenter | None:
        # 응답에 병원카테고리·병원대분류 이름이 들어가므로 함께 가져온다.
        return await CheckupCenter.get_or_none(id=center_id).select_related(
            "hospital_category", "group"
        )

    async def find_checkup_centers_paged(
        self,
        page_query: PageQuery,
        *,
        search: str | None = None,
        hospital_category_id: int | None = None,
        is_operation: bool | None = None,
        group_id: int | None = None,
    ) -> Page[CheckupCenter]:
        # 기존과 같이 최근에 고친 순서. 같은 시각이면 번호가 큰 순서로 고정한다.
        queryset = (
            CheckupCenter.all()
            .select_related("hospital_category", "group")
            .order_by("-updated_at", "-id")
        )
        if search is not None:
            queryset = queryset.filter(Q(name_kor__icontains=search) | Q(tel__icontains=search))
        if hospital_category_id is not None:
            queryset = queryset.filter(hospital_category_id=hospital_category_id)
        if is_operation is not None:
            queryset = queryset.filter(is_operation=is_operation)
        if group_id is not None:
            queryset = queryset.filter(group_id=group_id)
        return await paginate(queryset, page_query)

    async def exists_checkup_center_code(self, code: str) -> bool:
        return await CheckupCenter.filter(code=code).exists()

    async def get_hospital_category_by_code(self, code: str) -> HospitalCategory | None:
        return await HospitalCategory.get_or_none(code=code)

    async def find_center_groups(self) -> list[CenterGroup]:
        return await CenterGroup.all().order_by("id")
