from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.audit_log_lists.dependencies import get_audit_log_list_service
from app.audit_log_lists.schemas import (
    AccessLogListItem,
    AccessLogListQuery,
    AuditLogListItem,
    AuditLogListQuery,
)
from app.audit_log_lists.service import AuditLogListService
from app.auth.dependencies import get_client_info, get_current_admin
from app.auth.schemas import ClientInfo, CurrentAccount
from app.core.responses import ApiResponse, PageResponse, ok

router = APIRouter(prefix="/audit-logs", tags=["감사로그"])


@router.get(
    "",
    response_model=ApiResponse[PageResponse[AuditLogListItem]],
    status_code=status.HTTP_200_OK,
    summary="변경 기록 목록",
)
async def list_audit_logs(
    query: Annotated[AuditLogListQuery, Query()],
    current_account: Annotated[CurrentAccount, Depends(get_current_admin)],
    client: Annotated[ClientInfo, Depends(get_client_info)],
    service: Annotated[AuditLogListService, Depends(get_audit_log_list_service)],
) -> ApiResponse[PageResponse[AuditLogListItem]]:
    """감사로그 화면의 변경 기록 탭. 최근 기록부터. 읽기만 한다.

    기간을 주지 않으면 최근 90일(KST)이다. 줄마다 바뀌기 전·뒤 값을 함께 싣는다.
    조회할 때마다 열람 기록(LOG_VIEW)을 남긴다.

    - 403 ADMIN_REQUIRED: 병원 담당자
    - 400 VALIDATION_ERROR: 시작일이 종료일보다 늦음, 모르는 값
    """
    return ok(await service.list_audit_logs(query, current_account, client))


access_log_router = APIRouter(prefix="/access-logs", tags=["감사로그"])


@access_log_router.get(
    "",
    response_model=ApiResponse[PageResponse[AccessLogListItem]],
    status_code=status.HTTP_200_OK,
    summary="열람 기록 목록",
)
async def list_access_logs(
    query: Annotated[AccessLogListQuery, Query()],
    current_account: Annotated[CurrentAccount, Depends(get_current_admin)],
    client: Annotated[ClientInfo, Depends(get_client_info)],
    service: Annotated[AuditLogListService, Depends(get_audit_log_list_service)],
) -> ApiResponse[PageResponse[AccessLogListItem]]:
    """감사로그 화면의 열람 기록 탭. 최근 기록부터. 읽기만 한다.

    기간을 주지 않으면 최근 90일(KST)이다. 조회할 때마다 열람 기록(LOG_VIEW)을 남긴다.

    - 403 ADMIN_REQUIRED: 병원 담당자
    - 400 VALIDATION_ERROR: 시작일이 종료일보다 늦음, 모르는 값
    """
    return ok(await service.list_access_logs(query, current_account, client))
