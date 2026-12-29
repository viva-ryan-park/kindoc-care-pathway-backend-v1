"""CheckupResultDetailRepository 통합 테스트 — 실제 MySQL 에서 쿼리를 본다."""

from app.checkup_result_details.repository import CheckupResultDetailRepository
from app.db.models import CheckupResultDispatch, CheckupResultSummary
from app.enums.checkup_results import SummaryKind
from tests.factories.checkup_results import (
    create_checkup_result_detail,
    create_checkup_result_dispatch,
)

_repository = CheckupResultDetailRepository()


async def _create_summary(
    dispatch: CheckupResultDispatch,
    summary: str,
    status: SummaryKind | None = SummaryKind.HUMAN_PRIMARY,
) -> CheckupResultSummary:
    return await CheckupResultSummary.create(dispatch=dispatch, summary=summary, status=status)


async def test_find_details_leaves_out_other_checkup_results() -> None:
    mine = await create_checkup_result_detail()
    await create_checkup_result_detail()

    details = await _repository.find_details(mine.checkup_result_id)

    assert [detail.id for detail in details] == [mine.id]


async def test_find_latest_hospital_summary_leaves_out_other_dispatches() -> None:
    dispatch = await create_checkup_result_dispatch()
    await _create_summary(dispatch, "예전 소견")
    latest = await _create_summary(dispatch, "지금 소견")
    # 나중에 쓴 다른 사람의 소견
    await _create_summary(await create_checkup_result_dispatch(), "다른 사람 소견")

    found = await _repository.find_latest_hospital_summary(dispatch.id)

    assert found is not None
    assert (found.id, found.summary) == (latest.id, "지금 소견")


async def test_find_latest_hospital_summary_leaves_out_summary_without_kind() -> None:
    dispatch = await create_checkup_result_dispatch()
    hospital_summary = await _create_summary(dispatch, "병원 소견")
    await _create_summary(dispatch, "구분이 없는 소견", status=None)

    found = await _repository.find_latest_hospital_summary(dispatch.id)

    assert found is not None
    assert found.id == hospital_summary.id
