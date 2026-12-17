from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.auth.dependencies import get_client_info, get_current_account
from app.auth.schemas import ClientInfo, CurrentAccount
from app.core.responses import ApiResponse, ok
from app.follow_up_reports.dependencies import get_follow_up_report_service
from app.follow_up_reports.schemas import FollowUpReportListQuery, FollowUpReportListResponse
from app.follow_up_reports.service import FollowUpReportService

router = APIRouter(prefix="/follow-up-reports", tags=["추적관찰 보고서"])


@router.get(
    "",
    response_model=ApiResponse[FollowUpReportListResponse],
    status_code=status.HTTP_200_OK,
    summary="추적관찰 목록",
)
async def list_follow_up_reports(
    query: Annotated[FollowUpReportListQuery, Query()],
    current_account: Annotated[CurrentAccount, Depends(get_current_account)],
    client: Annotated[ClientInfo, Depends(get_client_info)],
    service: Annotated[FollowUpReportService, Depends(get_follow_up_report_service)],
) -> ApiResponse[FollowUpReportListResponse]:
    """발송 상태 순(발송불가 → 발송가능 → 발송예약 → 발송성공 → 발송실패 → 발송취소),
    등록(수정)일시 최근 순.

    발송 상태가 없는 결과는 소견확정이면 발송가능, 아니면 발송불가다.
    병원 담당자는 접근 범위 안의 운영 센터만 본다. 병원코드를 고르면 그 안에서 겹치는 센터만 본다.
    기간을 주지 않으면 최근 90일(KST)이다.
    발송 상태별 건수는 발송 상태 필터를 뺀 같은 조건으로 센다.
    조회할 때마다 열람 기록(SEARCH)을 남긴다.

    - 400 VALIDATION_ERROR: 시작일이 종료일보다 늦음, 모르는 값
    """
    return ok(await service.list_follow_up_reports(query, current_account, client))
