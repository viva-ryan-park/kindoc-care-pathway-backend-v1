from datetime import datetime, timedelta

from app.access_logs.schemas import AccessEntry
from app.access_logs.service import AccessLogService
from app.auth.schemas import ClientInfo, CurrentAccount
from app.checkup_centers.service import CheckupCenterService
from app.core.responses import PageData
from app.db.models import CheckupResultDispatch
from app.enums.access_logs import AccessAction
from app.enums.checkup_results import FollowUpSendState, SummaryState
from app.follow_up_reports.repository import FollowUpReportRepository
from app.follow_up_reports.schemas import (
    FollowUpReportListFilter,
    FollowUpReportListItem,
    FollowUpReportListQuery,
    FollowUpReportListResponse,
)
from app.lib.timezones import KST, kst_day_range, to_kst

# 목록 기간을 주지 않았을 때 (기존과 같음)
_DEFAULT_LIST_DAYS = 90


class FollowUpReportService:
    """추적관찰 보고서. 지금은 목록만 있다."""

    def __init__(
        self,
        repository: FollowUpReportRepository,
        center_service: CheckupCenterService,
        access_log_service: AccessLogService,
    ) -> None:
        self.repository = repository
        self.center_service = center_service
        self.access_log_service = access_log_service

    async def list_follow_up_reports(
        self, query: FollowUpReportListQuery, account: CurrentAccount, client: ClientInfo
    ) -> FollowUpReportListResponse:
        """추적관찰 목록. 범위·기간·열람 기록은 종합소견 목록과 같다.

        병원 담당자는 접근 범위 안의 운영 센터만 본다. 기간을 주지 않으면 종료일은 오늘(KST),
        시작일은 종료일 90일 전이다. 조회할 때마다 열람 기록에 SEARCH 와 검색 조건을 남긴다.
        검진 타입은 고정하지 않는다 (2026-12-18 결정, 기존은 종합만).
        """
        end_date = query.end_date or datetime.now(KST).date()
        start_date = query.start_date or end_date - timedelta(days=_DEFAULT_LIST_DAYS)
        list_filter = FollowUpReportListFilter(
            date_type=query.date_type,
            start_date=start_date,
            end_date=end_date,
            start_at=kst_day_range(start_date)[0],
            end_at=kst_day_range(end_date)[1],
            search=query.search,
            checkup_type=query.checkup_type,
            resv_type=query.resv_type,
            center_codes=query.center_codes,
            center_ids=await self.center_service.find_accessible_center_ids(account),
        )
        page = await self.repository.find_dispatches_paged(list_filter, query.send_state, query)
        counts = await self.repository.count_send_states(list_filter)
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
        return FollowUpReportListResponse(
            items=[_to_list_item(dispatch) for dispatch in page.items],
            page_data=PageData(
                page=page.page, pages=page.pages, size=page.size, total=page.total or 0
            ),
            send_state_counts={state: counts.get(state, 0) for state in FollowUpSendState},
        )


def follow_up_send_state(dispatch: CheckupResultDispatch) -> FollowUpSendState:
    """진행 상태 한 줄의 추적관찰 발송 상태. 저장소의 send_state_condition 과 같은 규칙이다."""
    if dispatch.send_state is not None:
        return FollowUpSendState(dispatch.send_state.value)
    if dispatch.summary_state == SummaryState.SUMMARY_CONFIRM:
        return FollowUpSendState.AVAILABLE
    return FollowUpSendState.UNAVAILABLE


def _to_list_item(dispatch: CheckupResultDispatch) -> FollowUpReportListItem:
    checkup_result = dispatch.checkup_result
    center = checkup_result.center
    return FollowUpReportListItem(
        id=checkup_result.id,
        resv_type=dispatch.resv_type,
        checkup_type=checkup_result.checkup_type,
        center_code=center.code,
        center_name=center.name_kor,
        target_name=checkup_result.target_name,
        target_birthday=checkup_result.target_birthday,
        target_gender=checkup_result.target_gender,
        checkup_date=to_kst(checkup_result.checkup_date).date(),
        is_third_party=dispatch.is_third_party,
        send_state=follow_up_send_state(dispatch),
        # 저장소가 거르고 정렬한 값과 같다 (발송 쪽 수정 시각, 없으면 처음 만든 시각)
        edited_at=dispatch.send_edited_at or dispatch.created_at,
        send_date=dispatch.send_date,
        account_name=None if dispatch.account is None else dispatch.account.name,
    )
