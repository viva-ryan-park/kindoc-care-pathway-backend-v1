from fastapi_pagination import Page

from app.core.pagination import PageQuery, paginate
from app.db.models import CheckupResultDispatch, CheckupResultMemo
from app.enums.checkup_results import MemoWriterType


class CheckupResultMemoRepository:
    async def find_dispatch(self, checkup_result_id: int) -> CheckupResultDispatch | None:
        """검진 결과의 진행 상태. 센터 범위를 볼 수 있게 검진 결과를 함께 읽는다."""
        return await CheckupResultDispatch.get_or_none(
            checkup_result_id=checkup_result_id
        ).select_related("checkup_result")

    async def find_memos_paged(
        self, dispatch_id: int, writer_type: MemoWriterType, page_query: PageQuery
    ) -> Page[CheckupResultMemo]:
        """작성 구분의 메모. 쓴 사람과 함께 최신순이다."""
        queryset = (
            CheckupResultMemo.filter(dispatch_id=dispatch_id, writer_type=writer_type)
            .select_related("account")
            .order_by("-id")
        )
        return await paginate(queryset, page_query)

    async def create_memo(
        self, dispatch_id: int, account_id: int, writer_type: MemoWriterType, memo: str
    ) -> CheckupResultMemo:
        return await CheckupResultMemo.create(
            dispatch_id=dispatch_id, account_id=account_id, writer_type=writer_type, memo=memo
        )

    async def find_memo(self, dispatch_id: int, memo_id: int) -> CheckupResultMemo | None:
        """그 진행 상태의 메모 하나. 다른 결과의 메모 번호면 None."""
        return await CheckupResultMemo.get_or_none(id=memo_id, dispatch_id=dispatch_id)

    async def delete_memo(self, memo_id: int) -> None:
        await CheckupResultMemo.filter(id=memo_id).delete()
