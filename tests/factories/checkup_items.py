"""검사 분류·항목·해석 기준 테스트 데이터."""

from itertools import count

from app.db.models import LargeCheckup, MiddleCheckup, SmallCheckup, SmallCheckupCriteria
from app.enums.checkup_items import SmallCheckupValueType

_sequence = count(1)


async def create_large_checkup(*, code: str | None = None, name: str = "혈액") -> LargeCheckup:
    """DB 에 저장한다 (통합 테스트용). 코드를 주지 않으면 겹치지 않는 코드를 붙인다."""
    return await LargeCheckup.create(code=code or f"CA{next(_sequence)}", name=name)


async def create_middle_checkup(
    *,
    code: str | None = None,
    name: str = "지질",
    large_checkup: LargeCheckup | None = None,
) -> MiddleCheckup:
    """DB 에 저장한다 (통합 테스트용). 대분류를 주지 않으면 새로 만든다."""
    return await MiddleCheckup.create(
        code=code or f"EX{next(_sequence)}",
        name=name,
        large_checkup=large_checkup or await create_large_checkup(),
    )


async def create_small_checkup(
    *,
    code: str | None = None,
    name: str = "HDL 콜레스테롤",
    middle_checkup: MiddleCheckup | None = None,
    unit: str = "",
    is_active: bool = True,
    is_result_use: bool = True,
    is_evaluation_use: bool = False,
    value_type: SmallCheckupValueType = SmallCheckupValueType.STRING,
    evaluation_name: str | None = None,
    evaluation_group: str | None = None,
    evaluation_sub_group: str | None = None,
    evaluation_group_display_name: str | None = None,
    evaluation_group_sort_order: int | None = None,
) -> SmallCheckup:
    """DB 에 저장한다 (통합 테스트용). 중분류를 주지 않으면 새로 만든다.

    대분류는 중분류의 대분류를 쓴다.
    """
    middle = middle_checkup or await create_middle_checkup()
    return await SmallCheckup.create(
        code=code or f"CH{next(_sequence)}",
        name=name,
        large_checkup_id=middle.large_checkup_id,
        middle_checkup=middle,
        detail="",
        precaution="",
        method="",
        unit=unit,
        is_active=is_active,
        is_result_use=is_result_use,
        is_evaluation_use=is_evaluation_use,
        value_type=value_type,
        evaluation_name=evaluation_name,
        evaluation_group=evaluation_group,
        evaluation_sub_group=evaluation_sub_group,
        evaluation_group_display_name=evaluation_group_display_name,
        evaluation_group_sort_order=evaluation_group_sort_order,
    )


async def create_small_checkup_criteria(
    *,
    small_checkup: SmallCheckup | None = None,
    is_active: bool = True,
    detail_graph_type: int = 1,
    is_positive: bool | None = None,
) -> SmallCheckupCriteria:
    """DB 에 저장한다 (통합 테스트용). 소분류를 주지 않으면 새로 만든다.

    정상 범위는 남 40~60, 여 50~70 이다.
    """
    return await SmallCheckupCriteria.create(
        small_checkup=small_checkup or await create_small_checkup(),
        male_min=40,
        male_max=60,
        female_min=50,
        female_max=70,
        detail_graph_type=detail_graph_type,
        is_positive=is_positive,
        is_active=is_active,
    )
