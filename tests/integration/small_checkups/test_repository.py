"""소분류·해석 기준 repository 통합 테스트 (실제 MySQL)."""

from datetime import UTC, datetime

import pytest
from tortoise.exceptions import IntegrityError
from tortoise.transactions import in_transaction

from app.db.config import DEFAULT_CONNECTION
from app.db.models import Account, SmallCheckup, SmallCheckupCriteria
from app.enums.checkup_items import SmallCheckupValueType
from app.small_checkups.repository import SmallCheckupRepository
from app.small_checkups.schemas import (
    SmallCheckupCreateData,
)
from tests.factories.accounts import create_account
from tests.factories.checkup_items import (
    create_large_checkup,
    create_middle_checkup,
    create_small_checkup,
    create_small_checkup_criteria,
)


async def test_find_small_checkups_orders_by_code_number() -> None:
    for code in ["CH10", "CH2", "CH1"]:
        await create_small_checkup(code=code)

    smalls = await SmallCheckupRepository().find_small_checkups()

    assert [small.code for small in smalls] == ["CH1", "CH2", "CH10"]


async def test_find_small_checkups_scope_filters_by_large_and_middle() -> None:
    large = await create_large_checkup()
    middle = await create_middle_checkup(large_checkup=large)
    other_middle = await create_middle_checkup(large_checkup=large)
    in_middle = await create_small_checkup(middle_checkup=middle)
    in_other_middle = await create_small_checkup(middle_checkup=other_middle)
    await create_small_checkup()
    repository = SmallCheckupRepository()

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

    smalls = await SmallCheckupRepository().find_small_checkups(search=search)

    assert [small.code for small in smalls] == codes


async def test_find_small_checkups_flags_filter_with_and() -> None:
    target = await create_small_checkup(
        is_active=False, is_result_use=False, is_evaluation_use=True
    )
    await create_small_checkup(is_active=False, is_result_use=False, is_evaluation_use=False)
    await create_small_checkup(is_active=False, is_result_use=True, is_evaluation_use=True)
    await create_small_checkup(is_active=True, is_result_use=False, is_evaluation_use=True)
    repository = SmallCheckupRepository()

    smalls = await repository.find_small_checkups(
        is_active=False, is_result_use=False, is_evaluation_use=True
    )

    assert [small.id for small in smalls] == [target.id]


async def test_create_small_checkup_saves_input_and_defaults() -> None:
    middle = await create_middle_checkup()

    created = await SmallCheckupRepository().create_small_checkup(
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
    repository = SmallCheckupRepository()

    found = await repository.get_small_checkup(small.id)

    assert found is not None
    assert found.large_checkup.id == small.large_checkup_id
    assert found.middle_checkup.id == small.middle_checkup_id
    assert await repository.get_small_checkup(999999) is None


async def test_exists_small_checkup_code_matches_exact_code() -> None:
    await create_small_checkup(code="CH12")
    repository = SmallCheckupRepository()

    assert await repository.exists_small_checkup_code("CH12") is True
    assert await repository.exists_small_checkup_code("CH1") is False


async def test_update_small_checkup_saves_changes() -> None:
    small = await create_small_checkup(name="HDL")
    repository = SmallCheckupRepository()

    await repository.update_small_checkup(small, {"name": "HDL-C", "unit": "mg/dL"})

    saved = await SmallCheckup.get(id=small.id)
    assert (saved.name, saved.unit) == ("HDL-C", "mg/dL")


async def test_get_active_criteria_returns_active_row_only() -> None:
    small = await create_small_checkup()
    await create_small_checkup_criteria(small_checkup=small, is_active=False)
    active = await create_small_checkup_criteria(small_checkup=small)
    no_active = await create_small_checkup()
    await create_small_checkup_criteria(small_checkup=no_active, is_active=False)
    repository = SmallCheckupRepository()

    found = await repository.get_active_criteria(small.id)

    assert found is not None
    assert found.id == active.id
    assert await repository.get_active_criteria(no_active.id) is None


async def test_replace_criteria_deactivates_only_that_small_checkup() -> None:
    small = await create_small_checkup()
    old = await create_small_checkup_criteria(small_checkup=small)
    other = await create_small_checkup_criteria()
    account = await create_account()
    repository = SmallCheckupRepository()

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
        account_id=account.id,
        reason="기준 조정",
    )

    saved = await SmallCheckupCriteria.get(id=created.id)
    assert (saved.account_id, saved.reason) == (account.id, "기준 조정")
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
    repository = SmallCheckupRepository()

    async with in_transaction(DEFAULT_CONNECTION):
        found = await repository.get_small_checkup_for_update(small.id)
        missing = await repository.get_small_checkup_for_update(999999)

    assert found is not None
    assert found.id == small.id
    assert missing is None


_CRITERIA_VALUES = {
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
}


async def test_replace_criteria_unknown_account_raises_integrity_error() -> None:
    small = await create_small_checkup()

    with pytest.raises(IntegrityError):
        await SmallCheckupRepository().replace_criteria(
            small.id, _CRITERIA_VALUES, account_id=999999, reason="기준 조정"
        )


async def test_criteria_account_deleted_keeps_row_and_clears_account() -> None:
    small = await create_small_checkup()
    account = await create_account()
    created = await SmallCheckupRepository().replace_criteria(
        small.id, _CRITERIA_VALUES, account_id=account.id, reason="기준 조정"
    )

    await Account.filter(id=account.id).delete()

    saved = await SmallCheckupCriteria.get(id=created.id)
    assert (saved.account_id, saved.reason) == (None, "기준 조정")


async def test_find_criteria_histories_orders_newest_first_with_account() -> None:
    small = await create_small_checkup()
    account = await create_account()
    repository = SmallCheckupRepository()
    imported = await create_small_checkup_criteria(small_checkup=small, is_active=False)
    first = await repository.replace_criteria(
        small.id, _CRITERIA_VALUES, account_id=account.id, reason="첫 조정"
    )
    second = await repository.replace_criteria(
        small.id, _CRITERIA_VALUES, account_id=account.id, reason="둘째 조정"
    )
    # 같은 시각이면 번호가 큰 것이 먼저다.
    same_time = datetime(2026, 12, 22, 5, 0, tzinfo=UTC)
    await SmallCheckupCriteria.filter(id__in=[first.id, second.id]).update(created_at=same_time)
    # 번호가 가장 작아도 시각이 가장 늦으면 맨 앞이다 (번호가 아니라 시각 순서).
    await SmallCheckupCriteria.filter(id=imported.id).update(
        created_at=datetime(2026, 12, 23, tzinfo=UTC)
    )
    await create_small_checkup_criteria()

    found = await repository.find_criteria_histories(small.id)

    assert [row.id for row in found] == [imported.id, second.id, first.id]
    assert [row.account.name if row.account else None for row in found] == [
        None,
        account.name,
        account.name,
    ]


async def test_exists_small_checkup() -> None:
    small = await create_small_checkup()
    repository = SmallCheckupRepository()

    assert await repository.exists_small_checkup(small.id) is True
    assert await repository.exists_small_checkup(999999) is False
