from datetime import date, datetime, timedelta

from app.access_logs.schemas import AccessEntry
from app.access_logs.service import AccessLogService
from app.auth.schemas import ClientInfo, CurrentAccount
from app.checkup_centers.service import CheckupCenterService
from app.checkup_result_lists.repository import CheckupResultListRepository
from app.checkup_result_lists.schemas import (
    CheckupResultListFilter,
    CheckupResultListItem,
    CheckupResultListQuery,
    CheckupResultListResponse,
)
from app.core.responses import PageData
from app.db.models import CheckupResultDispatch
from app.enums.access_logs import AccessAction
from app.enums.accounts import AccountRole
from app.enums.checkup_results import SummaryState
from app.lib.masking import mask_birthday, mask_name
from app.lib.timezones import KST, kst_day_range, to_kst

# 목록 기간을 주지 않았을 때 (기존과 같음)
_DEFAULT_LIST_DAYS = 90


class CheckupResultListService:
    """종합소견 목록. 등록·수정은 checkup_results 가 한다."""

    def __init__(
        self,
        repository: CheckupResultListRepository,
        center_service: CheckupCenterService,
        access_log_service: AccessLogService,
    ) -> None:
        self.repository = repository
        self.center_service = center_service
        self.access_log_service = access_log_service

    async def list_checkup_results(
        self, query: CheckupResultListQuery, account: CurrentAccount, client: ClientInfo
    ) -> CheckupResultListResponse:
        """종합소견 목록. 병원 담당자는 접근 범위 안의 운영 센터만 본다 (2026-12-17 결정).

        기간을 주지 않으면 종료일은 오늘(KST), 시작일은 종료일 90일 전이다 (기존과 같음).
        검색어를 넣은 조회만 열람 기록에 SEARCH 와 검색 조건(실제로 쓴 기간)을 남긴다.
        """
        end_date = query.end_date or datetime.now(KST).date()
        start_date = query.start_date or end_date - timedelta(days=_DEFAULT_LIST_DAYS)
        list_filter = CheckupResultListFilter(
            date_type=query.date_type,
            start_at=kst_day_range(start_date)[0],
            end_at=kst_day_range(end_date)[1],
            search=query.search,
            checkup_type=query.checkup_type,
            center_codes=query.center_codes,
            center_ids=await self.center_service.find_accessible_center_ids(account),
        )
        page = await self.repository.find_dispatches_paged(list_filter, query.summary_state, query)
        counts = await self.repository.count_summary_states(list_filter)
        # 개인정보(이름·생년월일)로 찾은 조회만 남긴다. 저장소가 검색어로 거르는 조건과 같다.
        if query.search:
            await self.access_log_service.record(
                AccessEntry(
                    action=AccessAction.SEARCH,
                    account=account,
                    detail=query.model_copy(
                        update={"start_date": start_date, "end_date": end_date}
                    ).model_dump(mode="json", by_alias=True),
                    ip_address=client.ip_address,
                    user_agent=client.user_agent,
                )
            )
        return CheckupResultListResponse(
            items=[_to_list_item(dispatch, account) for dispatch in page.items],
            page_data=PageData(
                page=page.page, pages=page.pages, size=page.size, total=page.total or 0
            ),
            summary_state_counts={state: counts.get(state, 0) for state in SummaryState},
        )


def _to_list_item(
    dispatch: CheckupResultDispatch, account: CurrentAccount
) -> CheckupResultListItem:
    checkup_result = dispatch.checkup_result
    center = checkup_result.center
    return CheckupResultListItem(
        id=checkup_result.id,
        resv_type=dispatch.resv_type,
        checkup_type=checkup_result.checkup_type,
        center_code=center.code,
        center_name=center.name_kor,
        target_name=_target_name(checkup_result.target_name, account),
        target_birthday=_target_birthday(checkup_result.target_birthday, account),
        target_gender=checkup_result.target_gender,
        checkup_date=to_kst(checkup_result.checkup_date).date(),
        is_third_party=dispatch.is_third_party,
        summary_state=dispatch.summary_state,
        # 저장소가 거르고 정렬한 값과 같다 (소견 수정 시각, 없으면 처음 만든 시각)
        edited_at=dispatch.summary_edited_at or dispatch.created_at,
        account_name=None if dispatch.account is None else dispatch.account.name,
    )


def _target_name(name: str, account: CurrentAccount) -> str:
    """관리자에게는 가린다. 병원 담당자는 자기 센터 수검자라 그대로 본다 (보안 기준서 AU-07)."""
    return mask_name(name) if account.account_role == AccountRole.ADMIN else name


def _target_birthday(birthday: date | None, account: CurrentAccount) -> str | None:
    """관리자에게는 연도만 보인다 (보안 기준서 AU-07)."""
    if birthday is None:
        return None
    return (
        mask_birthday(birthday)
        if account.account_role == AccountRole.ADMIN
        else birthday.isoformat()
    )
