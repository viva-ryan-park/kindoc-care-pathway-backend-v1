"""감사로그 화면의 조회 (기획 SC-14, UC-18). 기록을 남기는 일은 audit_logs·access_logs 가 한다."""

from datetime import datetime, timedelta

from app.access_logs.schemas import AccessEntry
from app.access_logs.service import AccessLogService
from app.audit_log_lists.repository import AuditLogListRepository
from app.audit_log_lists.schemas import AuditLogListFilter, AuditLogListItem, AuditLogListQuery
from app.auth.schemas import ClientInfo, CurrentAccount
from app.checkup_centers.service import CheckupCenterService
from app.core.pagination import to_page_response
from app.core.responses import PageResponse
from app.db.models import AuditLog
from app.enums.access_logs import AccessAction
from app.lib.timezones import KST, kst_day_range

# 기간을 주지 않았을 때 (종합소견 목록과 같음)
_DEFAULT_LIST_DAYS = 90


class AuditLogListService:
    def __init__(
        self,
        repository: AuditLogListRepository,
        center_service: CheckupCenterService,
        access_log_service: AccessLogService,
    ) -> None:
        self.repository = repository
        self.center_service = center_service
        self.access_log_service = access_log_service

    async def list_audit_logs(
        self, query: AuditLogListQuery, account: CurrentAccount, client: ClientInfo
    ) -> PageResponse[AuditLogListItem]:
        """변경 기록 목록 (2026-12-21 결정). 관리자만 부른다 (router 가 막는다).

        기간을 주지 않으면 종료일은 오늘(KST), 시작일은 종료일 90일 전이다.
        조회할 때마다 열람 기록에 LOG_VIEW 와 검색 조건(실제로 쓴 기간)을 남긴다.
        """
        end_date = query.end_date or datetime.now(KST).date()
        start_date = query.start_date or end_date - timedelta(days=_DEFAULT_LIST_DAYS)
        page = await self.repository.find_audit_logs_paged(
            AuditLogListFilter(
                start_at=kst_day_range(start_date)[0],
                end_at=kst_day_range(end_date)[1],
                center_id=query.center_id,
                account_id=query.account_id,
                action=query.action,
                target_type=query.target_type,
                target_id=query.target_id,
            ),
            query,
        )
        center_names = await self.center_service.find_center_names(
            sorted({log.center_id for log in page.items if log.center_id is not None})
        )
        detail = query.model_copy(update={"start_date": start_date, "end_date": end_date})
        await self.access_log_service.record(
            AccessEntry(
                action=AccessAction.LOG_VIEW,
                account=account,
                # 두 탭이 같은 행위를 쓰므로 어느 기록을 봤는지 함께 남긴다
                detail={"log": "AUDIT", **detail.model_dump(mode="json", by_alias=True)},
                ip_address=client.ip_address,
                user_agent=client.user_agent,
            )
        )
        return to_page_response(page, lambda log: _to_list_item(log, center_names))


def _to_list_item(log: AuditLog, center_names: dict[int, str]) -> AuditLogListItem:
    return AuditLogListItem(
        id=log.id,
        created_at=log.created_at,
        account_id=log.actor_account_id,
        actor_name=log.actor_name,
        actor_type=log.actor_type,
        center_id=log.center_id,
        center_name=None if log.center_id is None else center_names.get(log.center_id),
        action=log.action,
        target_type=log.target_type,
        target_id=log.target_id,
        before_value=log.before_value,
        after_value=log.after_value,
        reason=log.reason,
        login_email=log.login_email,
        ip_address=log.ip_address,
        user_agent=log.user_agent,
        request_id=log.request_id,
    )
