from typing import Any

from fastapi_pagination import Page
from tortoise.expressions import Q

from app.checkup_centers.schemas import CheckupCenterCreateData
from app.core.pagination import PageQuery, paginate
from app.db.models import CenterGroup, CheckupCenter, HospitalCategory


class CheckupCenterRepository:
    async def get_checkup_center(self, center_id: int) -> CheckupCenter | None:
        # 응답에 병원카테고리·병원대분류 이름이 들어가므로 함께 가져온다.
        return await CheckupCenter.get_or_none(id=center_id).select_related(
            "hospital_category", "group"
        )

    async def get_checkup_center_by_code(self, code: str) -> CheckupCenter | None:
        return await CheckupCenter.get_or_none(code=code)

    async def find_operating_center_ids_in_group(self, group_id: int) -> list[int]:
        """병원대분류에 속한 운영 중인 센터 번호. 번호 순서."""
        centers = (
            await CheckupCenter.filter(group_id=group_id, is_operation=True)
            .order_by("id")
            .only("id")
        )
        return [center.id for center in centers]

    async def find_centers_by_ids(self, center_ids: list[int] | None) -> list[CheckupCenter]:
        """번호가 맞는 센터. None 이면 모든 센터. 병원명 → 병원코드 순서.

        선택지에 쓰는 칸만 읽는다.
        """
        queryset = CheckupCenter.all()
        if center_ids is not None:
            queryset = queryset.filter(id__in=center_ids)
        return await queryset.order_by("name_kor", "code").only(
            "id", "code", "name_kor", "is_operation"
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

    async def exists_checkup_center_code(
        self, code: str, *, exclude_center_id: int | None = None
    ) -> bool:
        """exclude_center_id: 수정할 때 자기 센터는 빼고 본다."""
        queryset = CheckupCenter.filter(code=code)
        if exclude_center_id is not None:
            queryset = queryset.exclude(id=exclude_center_id)
        return await queryset.exists()

    async def create_checkup_center(self, data: CheckupCenterCreateData) -> CheckupCenter:
        return await CheckupCenter.create(
            code=data.code,
            name_kor=data.name_kor,
            hospital_category_id=data.hospital_category_id,
            tel=data.tel,
            address_full=data.address_full,
            group_id=data.group_id,
            is_operation=data.is_operation,
        )

    async def update_checkup_center(self, center: CheckupCenter, changes: dict[str, Any]) -> None:
        """changes: 바꿀 DB 칸 이름과 새 값."""
        await center.update_from_dict(changes).save()

    async def delete_checkup_center(self, center: CheckupCenter) -> None:
        await center.delete()

    async def get_hospital_category_by_code(self, code: str) -> HospitalCategory | None:
        return await HospitalCategory.get_or_none(code=code)

    async def get_hospital_category_by_name(self, name: str) -> HospitalCategory | None:
        return await HospitalCategory.get_or_none(name=name)

    async def get_or_create_center_group(self, group_name: str) -> tuple[CenterGroup, bool]:
        """이름으로 찾고 없으면 만든다. 새로 만들었으면 두 번째 값이 참.

        DB 비교 규칙이 대소문자를 가리지 않아 KMI 로 kmi 를 찾는다.
        동시에 같은 이름을 만들면 고유 제약에 걸린 쪽이 다시 조회한다 (Tortoise get_or_create).
        """
        return await CenterGroup.get_or_create(group_name=group_name)

    async def find_center_groups(self) -> list[CenterGroup]:
        return await CenterGroup.all().order_by("id")
