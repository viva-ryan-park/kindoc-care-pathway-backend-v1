"""CheckupResultMemoRepository 통합 테스트 — 실제 MySQL 에서 쿼리와 제약을 본다."""

from app.checkup_result_memos.repository import CheckupResultMemoRepository
from app.checkup_result_memos.schemas import MemoListQuery
from app.db.models import CheckupResult, CheckupResultMemo
from app.enums.checkup_results import MemoWriterType
from tests.factories.accounts import create_account
from tests.factories.checkup_results import (
    create_checkup_result_dispatch,
    create_checkup_result_memo,
)

_repository = CheckupResultMemoRepository()


def _query(page: int = 1) -> MemoListQuery:
    return MemoListQuery.model_validate(
        {"page": page, "writer": MemoWriterType.ADMIN}, by_name=True
    )


async def test_find_memos_paged_filters_writer_and_orders_newest_first() -> None:
    dispatch = await create_checkup_result_dispatch()
    older = await create_checkup_result_memo(dispatch=dispatch)
    newer = await create_checkup_result_memo(dispatch=dispatch)
    await create_checkup_result_memo(dispatch=dispatch, writer_type=MemoWriterType.HOSPITAL)

    page = await _repository.find_memos_paged(dispatch.id, MemoWriterType.ADMIN, _query())

    assert [memo.id for memo in page.items] == [newer.id, older.id]
    assert page.items[0].account.name == (await newer.account).name


async def test_create_memo_stores_writer_type_as_name() -> None:
    dispatch = await create_checkup_result_dispatch()
    account = await create_account()

    await _repository.create_memo(dispatch.id, account.id, MemoWriterType.HOSPITAL, "메모")

    saved = await CheckupResultMemo.get(dispatch_id=dispatch.id)
    assert (saved.account_id, saved.writer_type, saved.memo) == (
        account.id,
        MemoWriterType.HOSPITAL,
        "메모",
    )


async def test_memo_is_deleted_with_result_and_writer() -> None:
    by_result = await create_checkup_result_memo()
    by_writer = await create_checkup_result_memo()
    dispatch = await by_result.dispatch

    await CheckupResult.filter(id=dispatch.checkup_result_id).delete()
    await (await by_writer.account).delete()

    assert await CheckupResultMemo.all().count() == 0


async def test_find_memo_and_delete_memo_stay_in_result() -> None:
    memo = await create_checkup_result_memo()
    other_dispatch = await create_checkup_result_dispatch()

    assert await _repository.find_memo(other_dispatch.id, memo.id) is None
    found = await _repository.find_memo(memo.dispatch_id, memo.id)
    assert found is not None

    await _repository.delete_memo(memo.id)

    assert await CheckupResultMemo.all().count() == 0
