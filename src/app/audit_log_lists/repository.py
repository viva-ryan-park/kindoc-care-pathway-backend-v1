from fastapi_pagination import Page

from app.audit_log_lists.schemas import AccessLogListFilter, AuditLogListFilter
from app.core.pagination import PageQuery, paginate
from app.db.models import AccessLog, AuditLog


class AuditLogListRepository:
    async def find_audit_logs_paged(
        self, list_filter: AuditLogListFilter, page_query: PageQuery
    ) -> Page[AuditLog]:
        """변경 기록 한 페이지. 최근 기록부터."""
        queryset = AuditLog.filter(
            created_at__gte=list_filter.start_at, created_at__lt=list_filter.end_at
        )
        if list_filter.center_id is not None:
            queryset = queryset.filter(center_id=list_filter.center_id)
        if list_filter.account_id is not None:
            queryset = queryset.filter(actor_account_id=list_filter.account_id)
        if list_filter.action is not None:
            queryset = queryset.filter(action=list_filter.action)
        if list_filter.target_type is not None:
            queryset = queryset.filter(target_type=list_filter.target_type)
        if list_filter.target_id is not None:
            queryset = queryset.filter(target_id=list_filter.target_id)
        return await paginate(queryset.order_by("-id"), page_query)

    async def find_access_logs_paged(
        self, list_filter: AccessLogListFilter, page_query: PageQuery
    ) -> Page[AccessLog]:
        """열람 기록 한 페이지. 최근 기록부터. 본 계정을 함께 가져온다."""
        queryset = AccessLog.filter(
            created_at__gte=list_filter.start_at, created_at__lt=list_filter.end_at
        )
        if list_filter.center_id is not None:
            queryset = queryset.filter(center_id=list_filter.center_id)
        if list_filter.account_id is not None:
            queryset = queryset.filter(account_id=list_filter.account_id)
        if list_filter.action is not None:
            queryset = queryset.filter(action=list_filter.action)
        if list_filter.checkup_result_id is not None:
            queryset = queryset.filter(checkup_result_id=list_filter.checkup_result_id)
        return await paginate(queryset.select_related("account").order_by("-id"), page_query)
