"""감사로그 화면의 조회 (기획 SC-14, UC-18). 기록을 남기는 일은 audit_logs·access_logs 가 한다."""

from collections.abc import Iterable
from datetime import date, datetime, timedelta
from typing import Literal

from app.access_logs.schemas import AccessEntry
from app.access_logs.service import AccessLogService
from app.audit_log_lists.repository import AuditLogListRepository
from app.audit_log_lists.schemas import (
    AccessLogListFilter,
    AccessLogListItem,
    AccessLogListQuery,
    AuditLogListFilter,
    AuditLogListItem,
    AuditLogListQuery,
)
from app.auth.schemas import ClientInfo, CurrentAccount
from app.checkup_centers.service import CheckupCenterService
from app.core.pagination import to_page_response
from app.core.responses import PageResponse
from app.db.models import AccessLog, AuditLog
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
        start_date, end_date = _period(query.start_date, query.end_date)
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
        center_names = await self._center_names(log.center_id for log in page.items)
        await self._record_log_view(
            "AUDIT",
            query.model_copy(update={"start_date": start_date, "end_date": end_date}),
            account,
            client,
        )
        return to_page_response(page, lambda log: _to_audit_item(log, center_names))

    async def list_access_logs(
        self, query: AccessLogListQuery, account: CurrentAccount, client: ClientInfo
    ) -> PageResponse[AccessLogListItem]:
        """열람 기록 목록 (2026-12-21 결정). 관리자만 부른다 (router 가 막는다).

        기간 규칙과 LOG_VIEW 기록은 변경 기록 목록과 같다.
        """
        start_date, end_date = _period(query.start_date, query.end_date)
        page = await self.repository.find_access_logs_paged(
            AccessLogListFilter(
                start_at=kst_day_range(start_date)[0],
                end_at=kst_day_range(end_date)[1],
                center_id=query.center_id,
                account_id=query.account_id,
                action=query.action,
                checkup_result_id=query.checkup_result_id,
            ),
            query,
        )
        center_names = await self._center_names(log.center_id for log in page.items)
        await self._record_log_view(
            "ACCESS",
            query.model_copy(update={"start_date": start_date, "end_date": end_date}),
            account,
            client,
        )
        return to_page_response(page, lambda log: _to_access_item(log, center_names))

    async def _center_names(self, center_ids: Iterable[int | None]) -> dict[int, str]:
        return await self.center_service.find_center_names(
            sorted({center_id for center_id in center_ids if center_id is not None})
        )

    async def _record_log_view(
        self,
        log: Literal["AUDIT", "ACCESS"],
        query: AuditLogListQuery | AccessLogListQuery,
        account: CurrentAccount,
        client: ClientInfo,
    ) -> None:
        """열람 기록에 LOG_VIEW 와 검색 조건을 남긴다.

        두 탭이 같은 행위를 쓰므로 어느 기록을 봤는지(log) 함께 남긴다.
        """
        await self.access_log_service.record(
            AccessEntry(
                action=AccessAction.LOG_VIEW,
                account=account,
                detail={"log": log, **query.model_dump(mode="json", by_alias=True)},
                ip_address=client.ip_address,
                user_agent=client.user_agent,
            )
        )


def _period(start_date: date | None, end_date: date | None) -> tuple[date, date]:
    """실제로 쓸 기간. 종료일이 없으면 오늘(KST), 시작일이 없으면 종료일 90일 전."""
    end = end_date or datetime.now(KST).date()
    return start_date or end - timedelta(days=_DEFAULT_LIST_DAYS), end


def _to_audit_item(log: AuditLog, center_names: dict[int, str]) -> AuditLogListItem:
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


def _to_access_item(log: AccessLog, center_names: dict[int, str]) -> AccessLogListItem:
    return AccessLogListItem(
        id=log.id,
        created_at=log.created_at,
        account_id=log.account_id,
        account_name=log.account.name,
        actor_type=log.actor_type,
        center_id=log.center_id,
        center_name=None if log.center_id is None else center_names.get(log.center_id),
        action=log.action,
        checkup_result_id=log.checkup_result_id,
        detail=log.detail,
        reason_code=log.reason_code,
        reason_detail=log.reason_detail,
        ip_address=log.ip_address,
        user_agent=log.user_agent,
        request_id=log.request_id,
    )
