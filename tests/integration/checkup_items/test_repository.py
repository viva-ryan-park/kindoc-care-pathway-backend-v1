"""검사 분류·항목·해석 기준 테이블 제약 통합 테스트 (실제 MySQL)."""

import pytest
from tortoise.exceptions import IntegrityError, OperationalError
from tortoise.transactions import in_transaction

from app.checkup_items.repository import CheckupItemRepository
from app.checkup_items.schemas import (
    LargeCheckupCreateData,
    MiddleCheckupCreateData,
    SmallCheckupCreateData,
)
from app.db.models import LargeCheckup, MiddleCheckup, SmallCheckup, SmallCheckupCriteria
from app.enums.checkup_items import SmallCheckupValueType
from tests.factories.checkup_items import (
    create_large_checkup,
    create_middle_checkup,
    create_small_checkup,
    create_small_checkup_criteria,
)


async def test_create_large_checkup_duplicated_code_raises_integrity_error() -> None:
    await create_large_checkup(code="CA1")

    with pytest.raises(IntegrityError):
        await create_large_checkup(code="CA1")


async def test_create_middle_checkup_duplicated_code_raises_integrity_error() -> None:
    await create_middle_checkup(code="EX1")

    with pytest.raises(IntegrityError):
        await create_middle_checkup(code="EX1")


async def test_create_small_checkup_duplicated_code_raises_integrity_error() -> None:
    await create_small_checkup(code="CH1")

    with pytest.raises(IntegrityError):
        await create_small_checkup(code="CH1")


async def test_delete_large_checkup_with_middle_checkup_raises_error() -> None:
    middle = await create_middle_checkup()

    with pytest.raises((IntegrityError, OperationalError)):
        await LargeCheckup.filter(id=middle.large_checkup_id).delete()


async def test_delete_middle_checkup_with_small_checkup_raises_error() -> None:
    small = await create_small_checkup()

    with pytest.raises((IntegrityError, OperationalError)):
        await MiddleCheckup.filter(id=small.middle_checkup_id).delete()


async def test_delete_small_checkup_deletes_criterias() -> None:
    criteria = await create_small_checkup_criteria()

    await SmallCheckup.filter(id=criteria.small_checkup_id).delete()

    assert not await SmallCheckupCriteria.exists(id=criteria.id)


async def test_create_small_checkup_defaults_match_legacy() -> None:
    small = await create_small_checkup()

    saved = await SmallCheckup.get(id=small.id)
    assert saved.unit == ""
    assert saved.is_result_use is True
    assert saved.is_active is True
    assert saved.state == 1
    assert saved.is_normal_use is True
    assert saved.is_warning_use is True
    assert saved.value_type == SmallCheckupValueType.STRING
    assert saved.gender is None
    assert saved.evaluation_group is None


async def test_create_small_checkup_is_evaluation_use_default_is_false() -> None:
    middle = await create_middle_checkup()

    small = await SmallCheckup.create(
        code="CH1",
        name="HDL 콜레스테롤",
        large_checkup_id=middle.large_checkup_id,
        middle_checkup=middle,
        detail="",
        precaution="",
        method="",
    )

    saved = await SmallCheckup.get(id=small.id)
    assert saved.is_evaluation_use is False


async def test_create_small_checkup_criteria_defaults_match_legacy() -> None:
    small = await create_small_checkup()

    criteria = await SmallCheckupCriteria.create(small_checkup=small)

    saved = await SmallCheckupCriteria.get(id=criteria.id)
    assert saved.basic_graph_type == 0
    assert saved.detail_graph_type == 5
    assert saved.is_positive is None
    assert saved.is_active is True
    assert saved.male_min is None


async def test_create_small_checkup_criteria_keeps_inactive_rows() -> None:
    small = await create_small_checkup()
    await create_small_checkup_criteria(small_checkup=small, is_active=False)
    await create_small_checkup_criteria(small_checkup=small, is_active=True)

    rows = await SmallCheckupCriteria.filter(small_checkup_id=small.id).order_by("id")

    assert [row.is_active for row in rows] == [False, True]


async def test_find_large_checkups_orders_by_code_number() -> None:
    for code in ["CA10", "CA0", "CA2"]:
        await create_large_checkup(code=code)

    larges = await CheckupItemRepository().find_large_checkups()

    assert [large.code for large in larges] == ["CA0", "CA2", "CA10"]


async def test_find_middle_checkups_orders_by_code_number() -> None:
    for code in ["EX100", "EX9", "EX15"]:
        await create_middle_checkup(code=code)

    middles = await CheckupItemRepository().find_middle_checkups()

    assert [middle.code for middle in middles] == ["EX9", "EX15", "EX100"]


async def test_exists_large_checkup_code_matches_exact_code() -> None:
    await create_large_checkup(code="CA12")
    repository = CheckupItemRepository()

    assert await repository.exists_large_checkup_code("CA12") is True
    assert await repository.exists_large_checkup_code("CA1") is False


async def test_create_large_checkup_saves_code_and_name() -> None:
    created = await CheckupItemRepository().create_large_checkup(
        LargeCheckupCreateData(code="CA36", name="기타 검사")
    )

    saved = await LargeCheckup.get(id=created.id)
    assert (saved.code, saved.name) == ("CA36", "기타 검사")


async def test_update_large_checkup_saves_changes() -> None:
    large = await create_large_checkup(code="CA3", name="혈액")
    repository = CheckupItemRepository()

    await repository.update_large_checkup(large, {"name": "혈액 검사"})

    saved = await repository.get_large_checkup(large.id)
    assert saved is not None
    assert (saved.code, saved.name) == ("CA3", "혈액 검사")


async def test_get_large_checkup_unknown_id_returns_none() -> None:
    assert await CheckupItemRepository().get_large_checkup(999999) is None


async def test_exists_middle_checkup_code_matches_exact_code() -> None:
    await create_middle_checkup(code="EX12")
    repository = CheckupItemRepository()

    assert await repository.exists_middle_checkup_code("EX12") is True
    assert await repository.exists_middle_checkup_code("EX1") is False


async def test_create_middle_checkup_saves_code_name_and_large() -> None:
    large = await create_large_checkup()

    created = await CheckupItemRepository().create_middle_checkup(
        MiddleCheckupCreateData(code="EX159", name="기타", large_checkup_id=large.id)
    )

    saved = await MiddleCheckup.get(id=created.id)
    assert (saved.code, saved.name, saved.large_checkup_id) == ("EX159", "기타", large.id)


async def test_update_middle_checkup_saves_changes() -> None:
    middle = await create_middle_checkup(code="EX3", name="지질")
    other_large = await create_large_checkup()
    repository = CheckupItemRepository()

    await repository.update_middle_checkup(
        middle, {"name": "지질 검사", "large_checkup_id": other_large.id}
    )

    saved = await repository.get_middle_checkup(middle.id)
    assert saved is not None
    assert (saved.code, saved.name, saved.large_checkup_id) == ("EX3", "지질 검사", other_large.id)


async def test_get_middle_checkup_unknown_id_returns_none() -> None:
    assert await CheckupItemRepository().get_middle_checkup(999999) is None


async def test_update_small_checkups_large_checkup_changes_only_that_middle() -> None:
    middle = await create_middle_checkup()
    other_middle = await create_middle_checkup()
    moved = [
        await create_small_checkup(middle_checkup=middle),
        await create_small_checkup(middle_checkup=middle, is_evaluation_use=True),
    ]
    untouched = await create_small_checkup(middle_checkup=other_middle)
    new_large = await create_large_checkup()

    count = await CheckupItemRepository().update_small_checkups_large_checkup(
        middle.id, new_large.id
    )

    assert count == 2
    for small in moved:
        assert (await SmallCheckup.get(id=small.id)).large_checkup_id == new_large.id
    assert (
        await SmallCheckup.get(id=untouched.id)
    ).large_checkup_id == other_middle.large_checkup_id


async def test_find_checkups_search_large_match_returns_all_its_middles() -> None:
    large = await create_large_checkup(code="CA5", name="간 기능")
    lipid = await create_middle_checkup(code="EX1", name="지질", large_checkup=large)
    enzyme = await create_middle_checkup(code="EX2", name="효소", large_checkup=large)
    await create_middle_checkup(code="EX3", name="소변", large_checkup=await create_large_checkup())
    repository = CheckupItemRepository()

    larges = await repository.find_large_checkups(search="간 기능")
    middles = await repository.find_middle_checkups(search="간 기능")

    assert [item.id for item in larges] == [large.id]
    assert [item.id for item in middles] == [lipid.id, enzyme.id]


async def test_find_checkups_search_middle_match_returns_only_matching_middles() -> None:
    large = await create_large_checkup(code="CA5", name="혈액")
    lipid = await create_middle_checkup(code="EX1", name="지질", large_checkup=large)
    await create_middle_checkup(code="EX2", name="효소", large_checkup=large)
    # 맞는 중분류가 둘인 대분류도 한 번만 나온다.
    await create_middle_checkup(code="EX3", name="지질 2", large_checkup=large)
    repository = CheckupItemRepository()

    larges = await repository.find_large_checkups(search="지질")
    middles = await repository.find_middle_checkups(search="지질")

    assert [item.id for item in larges] == [large.id]
    assert [item.code for item in middles] == ["EX1", "EX3"]
    assert lipid.id == middles[0].id


@pytest.mark.parametrize(("search", "count"), [("ca12", 1), ("ex7", 1), ("간기능", 0)])
async def test_find_checkups_search_ignores_case_but_not_spaces(search: str, count: int) -> None:
    large = await create_large_checkup(code="CA12", name="간 기능")
    await create_middle_checkup(code="EX7", name="효소", large_checkup=large)

    larges = await CheckupItemRepository().find_large_checkups(search=search)

    assert len(larges) == count


async def test_find_small_checkups_orders_by_code_number() -> None:
    for code in ["CH10", "CH2", "CH1"]:
        await create_small_checkup(code=code)

    smalls = await CheckupItemRepository().find_small_checkups()

    assert [small.code for small in smalls] == ["CH1", "CH2", "CH10"]


async def test_find_small_checkups_scope_filters_by_large_and_middle() -> None:
    large = await create_large_checkup()
    middle = await create_middle_checkup(large_checkup=large)
    other_middle = await create_middle_checkup(large_checkup=large)
    in_middle = await create_small_checkup(middle_checkup=middle)
    in_other_middle = await create_small_checkup(middle_checkup=other_middle)
    await create_small_checkup()
    repository = CheckupItemRepository()

    by_large = await repository.find_small_checkups(large_checkup_id=large.id)
    by_middle = await repository.find_small_checkups(middle_checkup_id=middle.id)
    by_both = await repository.find_small_checkups(
        large_checkup_id=large.id, middle_checkup_id=middle.id
    )
    by_mismatch = await repository.find_small_checkups(
        large_checkup_id=(await create_large_checkup()).id, middle_checkup_id=middle.id
    )
    by_unknown = await repository.find_small_checkups(middle_checkup_id=999999)

    assert [small.id for small in by_large] == [in_middle.id, in_other_middle.id]
    assert [small.id for small in by_middle] == [in_middle.id]
    assert [small.id for small in by_both] == [in_middle.id]
    assert by_mismatch == []
    assert by_unknown == []


@pytest.mark.parametrize(
    ("search", "codes"),
    [("ch12", ["CH12"]), ("콜레", ["CH12", "CH13"]), ("HDL 콜", ["CH12"]), ("HDL콜", [])],
)
async def test_find_small_checkups_search_name_or_code(search: str, codes: list[str]) -> None:
    await create_small_checkup(code="CH12", name="HDL 콜레스테롤")
    await create_small_checkup(code="CH13", name="총콜레스테롤")
    await create_small_checkup(code="CH14", name="혈당")

    smalls = await CheckupItemRepository().find_small_checkups(search=search)

    assert [small.code for small in smalls] == codes


async def test_find_small_checkups_flags_filter_with_and() -> None:
    target = await create_small_checkup(
        is_active=False, is_result_use=False, is_evaluation_use=True
    )
    await create_small_checkup(is_active=False, is_result_use=False, is_evaluation_use=False)
    await create_small_checkup(is_active=False, is_result_use=True, is_evaluation_use=True)
    await create_small_checkup(is_active=True, is_result_use=False, is_evaluation_use=True)
    repository = CheckupItemRepository()

    smalls = await repository.find_small_checkups(
        is_active=False, is_result_use=False, is_evaluation_use=True
    )

    assert [small.id for small in smalls] == [target.id]


async def test_create_small_checkup_saves_input_and_defaults() -> None:
    middle = await create_middle_checkup()

    created = await CheckupItemRepository().create_small_checkup(
        SmallCheckupCreateData(
            code="CH760",
            name="새 검사",
            large_checkup_id=middle.large_checkup_id,
            middle_checkup_id=middle.id,
            unit="mg/dL",
            value_type=SmallCheckupValueType.DECIMAL,
            is_active=False,
            is_result_use=False,
        )
    )

    saved = await SmallCheckup.get(id=created.id)
    assert (saved.code, saved.name, saved.unit, saved.value_type) == (
        "CH760",
        "새 검사",
        "mg/dL",
        SmallCheckupValueType.DECIMAL,
    )
    assert (saved.large_checkup_id, saved.middle_checkup_id) == (
        middle.large_checkup_id,
        middle.id,
    )
    assert (saved.is_active, saved.is_result_use, saved.is_evaluation_use) == (False, False, False)
    # 받지 않는 칸은 모델 기본값 (2026-12-16 결정).
    assert (saved.detail, saved.precaution, saved.method, saved.sub_title) == ("", "", "", "")
    assert (saved.state, saved.is_normal_use, saved.is_warning_use) == (1, True, True)
    assert (saved.gender, saved.evaluation_group) == (None, None)


async def test_get_small_checkup_loads_categories() -> None:
    small = await create_small_checkup()
    repository = CheckupItemRepository()

    found = await repository.get_small_checkup(small.id)

    assert found is not None
    assert found.large_checkup.id == small.large_checkup_id
    assert found.middle_checkup.id == small.middle_checkup_id
    assert await repository.get_small_checkup(999999) is None


async def test_exists_small_checkup_code_matches_exact_code() -> None:
    await create_small_checkup(code="CH12")
    repository = CheckupItemRepository()

    assert await repository.exists_small_checkup_code("CH12") is True
    assert await repository.exists_small_checkup_code("CH1") is False


async def test_update_small_checkup_saves_changes() -> None:
    small = await create_small_checkup(name="HDL")
    repository = CheckupItemRepository()

    await repository.update_small_checkup(small, {"name": "HDL-C", "unit": "mg/dL"})

    saved = await SmallCheckup.get(id=small.id)
    assert (saved.name, saved.unit) == ("HDL-C", "mg/dL")


async def test_get_active_criteria_returns_active_row_only() -> None:
    small = await create_small_checkup()
    await create_small_checkup_criteria(small_checkup=small, is_active=False)
    active = await create_small_checkup_criteria(small_checkup=small)
    no_active = await create_small_checkup()
    await create_small_checkup_criteria(small_checkup=no_active, is_active=False)
    repository = CheckupItemRepository()

    found = await repository.get_active_criteria(small.id)

    assert found is not None
    assert found.id == active.id
    assert await repository.get_active_criteria(no_active.id) is None


async def test_replace_criteria_deactivates_only_that_small_checkup() -> None:
    small = await create_small_checkup()
    old = await create_small_checkup_criteria(small_checkup=small)
    other = await create_small_checkup_criteria()
    repository = CheckupItemRepository()

    created = await repository.replace_criteria(
        small.id,
        {
            "male_min": 41.0,
            "male_max": None,
            "female_min": 51.0,
            "female_max": None,
            "graph_male_min": 0.0,
            "graph_male_max": 100.0,
            "graph_female_min": 0.0,
            "graph_female_max": 100.0,
            "basic_graph_type": 3,
            "detail_graph_type": 1,
            "is_positive": None,
        },
    )

    saved = await SmallCheckupCriteria.get(id=created.id)
    assert (saved.small_checkup_id, saved.is_active, saved.male_min, saved.male_max) == (
        small.id,
        True,
        41.0,
        None,
    )
    assert (saved.graph_male_max, saved.basic_graph_type, saved.detail_graph_type) == (100.0, 3, 1)
    assert (await SmallCheckupCriteria.get(id=old.id)).is_active is False
    assert (await SmallCheckupCriteria.get(id=other.id)).is_active is True


async def test_get_small_checkup_for_update_returns_row_or_none() -> None:
    small = await create_small_checkup()
    repository = CheckupItemRepository()

    async with in_transaction():
        found = await repository.get_small_checkup_for_update(small.id)
        missing = await repository.get_small_checkup_for_update(999999)

    assert found is not None
    assert found.id == small.id
    assert missing is None
