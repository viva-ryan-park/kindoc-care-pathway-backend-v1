from tortoise.expressions import Q

from app.db.models import MiddleCheckup, SmallCheckup


class ResultInputCheckupRepository:
    async def find_middle_checkups(self, search: str | None) -> list[MiddleCheckup]:
        """중분류 번호 순서. 검색어는 중분류 이름·코드나 그 안 소분류 이름·코드·설명과 맞으면 된다.

        맞은 중분류는 소분류를 모두 준다 (기존과 같음).
        """
        queryset = MiddleCheckup.all()
        if search:
            upper_search = search.upper()
            queryset = queryset.filter(
                Q(name__icontains=search)
                | Q(code__icontains=upper_search)
                | Q(small_checkups__name__icontains=search)
                | Q(small_checkups__code__icontains=upper_search)
                | Q(small_checkups__sub_title__icontains=search)
            ).distinct()
        return await queryset.order_by("id")

    async def find_result_input_small_checkups(
        self, middle_checkup_ids: list[int]
    ) -> list[SmallCheckup]:
        """중분류들의 결과 입력 대상이면서 사용 중인 소분류. 번호 순서."""
        return await SmallCheckup.filter(
            middle_checkup_id__in=middle_checkup_ids, is_result_use=True, is_active=True
        ).order_by("id")
