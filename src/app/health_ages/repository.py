from app.db.models import (
    CheckupResult,
    CheckupResultDetail,
    CheckupResultDispatch,
    CheckupResultHealthAge,
)
from app.health_ages.schemas import HealthAgeCreateData


class HealthAgeRepository:
    async def find_checkup_result(self, checkup_result_id: int) -> CheckupResult | None:
        return await CheckupResult.get_or_none(id=checkup_result_id)

    async def find_details(self, checkup_result_id: int) -> list[CheckupResultDetail]:
        """결과 값을 저장한 순서로. 소분류·대분류·중분류·해석 기준을 함께 가져온다."""
        return (
            await CheckupResultDetail.filter(checkup_result_id=checkup_result_id)
            .select_related(
                "small_checkup__large_checkup",
                "small_checkup__middle_checkup",
                "small_checkup_criteria",
            )
            .order_by("id")
        )

    async def find_detail_ids(self, checkup_result_id: int) -> list[int]:
        """지금 저장된 결과 값의 번호. 결과를 고치면 결과 값을 새로 넣어 번호가 바뀐다."""
        details = (
            await CheckupResultDetail.filter(checkup_result_id=checkup_result_id)
            .order_by("id")
            .only("id")
        )
        return [detail.id for detail in details]

    async def lock_dispatch(self, checkup_result_id: int) -> None:
        """결과를 고치는 일과 겹치지 않게 진행 상태 한 줄을 잠근다. 트랜잭션 안에서 부른다.

        검진 결과 수정과 일괄 등록 덮어쓰기도 같은 줄을 먼저 잠근다.
        """
        await CheckupResultDispatch.select_for_update().get_or_none(
            checkup_result_id=checkup_result_id
        )

    async def find_health_ages(self, checkup_result_id: int) -> list[CheckupResultHealthAge]:
        return await CheckupResultHealthAge.filter(checkup_result_id=checkup_result_id)

    async def create_health_ages(
        self, checkup_result_id: int, health_ages: list[HealthAgeCreateData]
    ) -> None:
        await CheckupResultHealthAge.bulk_create(
            [
                CheckupResultHealthAge(
                    checkup_result_id=checkup_result_id,
                    organ=health_age.organ,
                    health_age=health_age.health_age,
                    peer_rank=health_age.peer_rank,
                    best_age_difference=health_age.best_age_difference,
                )
                for health_age in health_ages
            ]
        )

    async def delete_health_ages(self, checkup_result_id: int) -> None:
        await CheckupResultHealthAge.filter(checkup_result_id=checkup_result_id).delete()
