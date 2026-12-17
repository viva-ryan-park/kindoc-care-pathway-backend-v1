from app.db.models import SmallCheckup, SmallCheckupCriteria


class CheckupResultValueRepository:
    async def find_small_checkups_by_codes(self, codes: list[str]) -> list[SmallCheckup]:
        """코드가 맞는 소분류. 사용 중지도 가져온다 (없는 코드와 사용 중지를 나눠 알리려고)."""
        return await SmallCheckup.filter(code__in=codes)

    async def find_active_criterias(
        self, small_checkup_ids: list[int]
    ) -> list[SmallCheckupCriteria]:
        """지금 쓰는 해석 기준. 번호 순서."""
        return await SmallCheckupCriteria.filter(
            small_checkup_id__in=small_checkup_ids, is_active=True
        ).order_by("id")
