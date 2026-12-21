from loguru import logger

from app.auth.schemas import CurrentAccount
from app.checkup_centers.service import CheckupCenterService
from app.checkup_result_memos.exceptions import (
    CheckupResultAccessDeniedError,
    CheckupResultNotFoundError,
    MemoDeleteDeniedError,
    MemoNotFoundError,
)
from app.checkup_result_memos.repository import CheckupResultMemoRepository
from app.checkup_result_memos.schemas import (
    MEMO_PAGE_SIZE,
    MemoAuthor,
    MemoCreateRequest,
    MemoItem,
    MemoListQuery,
    MemoListResponse,
)
from app.core.responses import PageData
from app.db.models import Account, CheckupResultDispatch, CheckupResultMemo
from app.enums.accounts import AccountRole
from app.enums.checkup_results import MemoWriterType


class CheckupResultMemoService:
    def __init__(
        self, repository: CheckupResultMemoRepository, center_service: CheckupCenterService
    ) -> None:
        self.repository = repository
        self.center_service = center_service

    async def list_memos(
        self, checkup_result_id: int, query: MemoListQuery, account: CurrentAccount
    ) -> MemoListResponse:
        """작성 구분의 메모를 최신순으로 준다 (기존과 같음).

        관리자는 관리자 메모와 병원 메모를 모두 보고, 병원 담당자는 병원 메모만 본다.
        메모는 수검자 정보가 아니라 담당자끼리 남기는 글이라 열람 기록은 남기지 않는다.

        - 없는 결과: CheckupResultNotFoundError (404)
        - 다룰 수 없는 센터의 결과: CheckupResultAccessDeniedError (403)
        """
        dispatch = await self._find_accessible_dispatch(checkup_result_id, account)
        writer_type = (
            query.writer if account.account_role == AccountRole.ADMIN else MemoWriterType.HOSPITAL
        )
        return await self._list(dispatch.id, writer_type, query)

    async def create_memo(
        self, checkup_result_id: int, request: MemoCreateRequest, account: CurrentAccount
    ) -> MemoListResponse:
        """메모를 쓴다. 작성 구분은 계정 역할로 정하고, 그 구분의 첫 페이지를 준다 (기존과 같음).

        - 없는 결과: CheckupResultNotFoundError (404)
        - 다룰 수 없는 센터의 결과: CheckupResultAccessDeniedError (403)
        """
        dispatch = await self._find_accessible_dispatch(checkup_result_id, account)
        writer_type = _writer_type(account.account_role)
        await self.repository.create_memo(dispatch.id, account.id, writer_type, request.memo)
        logger.info("memo_created", checkup_result_id=checkup_result_id, account_id=account.id)
        return await self._list(dispatch.id, writer_type, _first_page())

    async def delete_memo(
        self, checkup_result_id: int, memo_id: int, account: CurrentAccount
    ) -> MemoListResponse:
        """자기가 쓴 메모를 지우고, 자기 작성 구분의 첫 페이지를 준다.

        - 없는 결과: CheckupResultNotFoundError (404)
        - 다룰 수 없는 센터의 결과: CheckupResultAccessDeniedError (403)
        - 이 결과에 없는 메모: MemoNotFoundError (404)
        - 남이 쓴 메모: MemoDeleteDeniedError (403)
        """
        dispatch = await self._find_accessible_dispatch(checkup_result_id, account)
        memo = await self.repository.find_memo(dispatch.id, memo_id)
        if memo is None:
            raise MemoNotFoundError(details=[{"memoId": memo_id}])
        if memo.account_id != account.id:
            raise MemoDeleteDeniedError(details=[{"memoId": memo_id}])
        await self.repository.delete_memo(memo_id)
        logger.info("memo_deleted", checkup_result_id=checkup_result_id, account_id=account.id)
        return await self._list(dispatch.id, _writer_type(account.account_role), _first_page())

    async def _list(
        self, dispatch_id: int, writer_type: MemoWriterType, query: MemoListQuery
    ) -> MemoListResponse:
        page = await self.repository.find_memos_paged(dispatch_id, writer_type, query)
        return MemoListResponse(
            items=[_to_item(memo) for memo in page.items],
            page_data=PageData(
                page=page.page, pages=page.pages, size=page.size, total=page.total or 0
            ),
        )

    async def _find_accessible_dispatch(
        self, checkup_result_id: int, account: CurrentAccount
    ) -> CheckupResultDispatch:
        """없으면 404, 다룰 수 없는 센터면 403."""
        dispatch = await self.repository.find_dispatch(checkup_result_id)
        if dispatch is None:
            raise CheckupResultNotFoundError()
        accessible_center_ids = await self.center_service.find_accessible_center_ids(account)
        if (
            accessible_center_ids is not None
            and dispatch.checkup_result.center_id not in accessible_center_ids
        ):
            raise CheckupResultAccessDeniedError()
        return dispatch


def _writer_type(account_role: AccountRole) -> MemoWriterType:
    """관리자는 ADMIN, 병원 담당자는 HOSPITAL (기존과 같음)."""
    return MemoWriterType.ADMIN if account_role == AccountRole.ADMIN else MemoWriterType.HOSPITAL


def _first_page() -> MemoListQuery:
    return MemoListQuery.model_validate(
        {"page": 1, "size": MEMO_PAGE_SIZE, "writer": MemoWriterType.ADMIN}, by_name=True
    )


def _to_item(memo: CheckupResultMemo) -> MemoItem:
    author: Account = memo.account
    return MemoItem(
        id=memo.id,
        memo=memo.memo,
        created_at=memo.created_at,
        updated_at=memo.updated_at,
        author=MemoAuthor(
            id=author.id,
            name=author.name,
            email=author.email,
            role=_writer_type(AccountRole(author.account_role)),
        ),
    )
