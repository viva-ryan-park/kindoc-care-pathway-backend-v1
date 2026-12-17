"""CheckupResultValueRepository 통합 테스트 (실제 MySQL). 등록 저장소 테스트에서 옮겼다."""

from app.checkup_result_values.repository import CheckupResultValueRepository
from tests.factories.checkup_items import create_small_checkup, create_small_checkup_criteria


async def test_find_active_criterias_returns_only_active() -> None:
    small_checkup = await create_small_checkup()
    await create_small_checkup_criteria(small_checkup=small_checkup, is_active=False)
    active = await create_small_checkup_criteria(small_checkup=small_checkup)

    found = await CheckupResultValueRepository().find_active_criterias([small_checkup.id])

    assert [criteria.id for criteria in found] == [active.id]


async def test_find_small_checkups_by_codes_includes_inactive() -> None:
    active = await create_small_checkup(code="CH131")
    inactive = await create_small_checkup(code="CH132", is_active=False)
    await create_small_checkup(code="CH133")

    small_checkups = await CheckupResultValueRepository().find_small_checkups_by_codes(
        ["CH131", "CH132", "CH999"]
    )

    assert sorted(small_checkup.id for small_checkup in small_checkups) == [active.id, inactive.id]
