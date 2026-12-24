"""유소견 판정 범위 테이블 통합 테스트 — 실제 DB 에 저장되는 모양을 본다."""

import pytest
from tortoise.exceptions import IntegrityError

from app.db.models import SmallCheckupCriteria, SmallCheckupEvaluationRange
from app.enums.checkup_results import EvaluationLevel
from tests.factories.checkup_items import create_small_checkup_criteria


async def test_same_level_can_have_low_and_high_ranges() -> None:
    # BMI 처럼 질환의심이 낮은 쪽과 높은 쪽 둘이다
    criteria = await create_small_checkup_criteria()
    await SmallCheckupEvaluationRange.create(
        small_checkup_criteria=criteria,
        evaluation_level=EvaluationLevel.HIGH,
        evaluation_male_max=18.5,
        evaluation_female_max=18.5,
    )
    await SmallCheckupEvaluationRange.create(
        small_checkup_criteria=criteria,
        evaluation_level=EvaluationLevel.HIGH,
        evaluation_male_min=30,
        evaluation_female_min=30,
    )

    ranges = await SmallCheckupEvaluationRange.filter(
        small_checkup_criteria_id=criteria.id
    ).order_by("id")

    assert [
        (
            row.evaluation_level,
            row.evaluation_male_min,
            row.evaluation_male_max,
            row.evaluation_female_min,
            row.evaluation_female_max,
            row.evaluation_keywords,
        )
        for row in ranges
    ] == [
        (EvaluationLevel.HIGH, None, 18.5, None, 18.5, []),
        (EvaluationLevel.HIGH, 30, None, 30, None, []),
    ]


async def test_keywords_are_saved_in_order() -> None:
    criteria = await create_small_checkup_criteria()
    await SmallCheckupEvaluationRange.create(
        small_checkup_criteria=criteria,
        evaluation_level=EvaluationLevel.LOW,
        evaluation_keywords=["정상체중", "표준", "정상"],
    )

    saved = await SmallCheckupEvaluationRange.get(small_checkup_criteria_id=criteria.id)

    assert saved.evaluation_keywords == ["정상체중", "표준", "정상"]


async def test_unknown_criteria_is_rejected_by_db() -> None:
    with pytest.raises(IntegrityError):
        await SmallCheckupEvaluationRange.create(
            small_checkup_criteria_id=999_999, evaluation_level=EvaluationLevel.LOW
        )


async def test_ranges_are_deleted_with_criteria() -> None:
    criteria = await create_small_checkup_criteria()
    other = await create_small_checkup_criteria()
    for target in (criteria, other):
        await SmallCheckupEvaluationRange.create(
            small_checkup_criteria=target, evaluation_level=EvaluationLevel.LOW
        )

    await SmallCheckupCriteria.filter(id=criteria.id).delete()

    [remaining] = await SmallCheckupEvaluationRange.all()
    assert remaining.small_checkup_criteria_id == other.id
