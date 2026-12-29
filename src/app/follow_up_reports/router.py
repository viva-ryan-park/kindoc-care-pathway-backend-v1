from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, status

from app.auth.dependencies import get_client_info, get_current_account
from app.auth.schemas import ClientInfo, CurrentAccount
from app.core.responses import ApiResponse, ok
from app.follow_up_reports.dependencies import get_follow_up_report_service
from app.follow_up_reports.schemas import (
    FollowUpReportListQuery,
    FollowUpReportListResponse,
    FollowUpReportResponse,
    FollowUpStateLogItem,
    SendReservationRequest,
    SendReservationResponse,
    SendStateResponse,
)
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
    """발송 상태 순(발송가능 → 발송예약 → 발송성공 → 발송실패 → 발송취소),
    등록(수정)일시 최근 순.

    발송 상태가 없는 결과는 발송가능이다. 검진 결과를 등록하면 바로 발송가능이다.
    병원 담당자는 접근 범위 안의 운영 센터만 본다. 병원코드를 고르면 그 안에서 겹치는 센터만 본다.
    기간을 주지 않으면 최근 90일(KST)이다.
    발송 상태별 건수는 발송 상태 필터를 뺀 같은 조건으로 센다.
    검색어(이름·생년월일)를 넣은 조회만 열람 기록(SEARCH)을 남긴다.

    - 400 VALIDATION_ERROR: 시작일이 종료일보다 늦음, 모르는 값
    """
    return ok(await service.list_follow_up_reports(query, current_account, client))


@router.get(
    "/{checkupResultId}",
    response_model=ApiResponse[FollowUpReportResponse],
    status_code=status.HTTP_200_OK,
    summary="추적관찰 보고서 조회",
)
async def get_follow_up_report(
    checkup_result_id: Annotated[int, Path(alias="checkupResultId", description="검진 결과 번호")],
    current_account: Annotated[CurrentAccount, Depends(get_current_account)],
    client: Annotated[ClientInfo, Depends(get_client_info)],
    service: Annotated[FollowUpReportService, Depends(get_follow_up_report_service)],
) -> ApiResponse[FollowUpReportResponse]:
    """보고서에 넣는 값 한 벌. 병원 소견, 내시경 판독문, 부위별 건강나이,
    중분류별 검사 항목과 검사 설명이다.

    지금 저장된 값이라 발송 상태와 상관없이 열린다. 수검자 이름을 가리지 않는다.
    주의 항목은 검사 항목의 isWarning 으로 고른다.
    건강나이가 한 부위라도 비어 있으면 AI 서버에서 다시 받아 채운다. 받지 못한 부위는 빠진다.
    볼 때마다 열람 기록(VIEW)을 남긴다.

    - 404 CHECKUP_RESULT_NOT_FOUND: 없는 검진 결과
    - 403 CENTER_ACCESS_DENIED: 다룰 수 없는 센터의 결과
    - 403 ACCESS_REASON_REQUIRED: 관리자가 열람 사유를 등록하지 않음
    """
    return ok(await service.get_follow_up_report(checkup_result_id, current_account, client))


@router.get(
    "/{checkupResultId}/state-logs",
    response_model=ApiResponse[list[FollowUpStateLogItem]],
    status_code=status.HTTP_200_OK,
    summary="추적관찰 보고서 상태 이력",
)
async def list_follow_up_state_logs(
    checkup_result_id: Annotated[int, Path(alias="checkupResultId", description="검진 결과 번호")],
    current_account: Annotated[CurrentAccount, Depends(get_current_account)],
    service: Annotated[FollowUpReportService, Depends(get_follow_up_report_service)],
) -> ApiResponse[list[FollowUpStateLogItem]]:
    """발송 상태가 바뀐 이력. 최신순이고 이력이 없으면 빈 목록이다.

    변경 내용은 추적관찰 목록과 같은 발송 상태다. 검진 결과를 등록하면 발송가능 줄이 남고,
    검진 결과를 고친 일은 남지 않는다.
    병원 담당자가 보면 같은 그룹 병원 담당자가 아닌 변경자(관리자 등)는 null 이다.
    수검자 개인정보가 없어 열람 기록은 남기지 않는다.

    - 404 CHECKUP_RESULT_NOT_FOUND: 없는 검진 결과
    - 403 CENTER_ACCESS_DENIED: 다룰 수 없는 센터의 결과
    """
    return ok(await service.list_state_logs(checkup_result_id, current_account))


@router.post(
    "/send-reservations",
    response_model=ApiResponse[SendReservationResponse],
    status_code=status.HTTP_200_OK,
    summary="추적관찰 보고서 발송 예약",
)
async def reserve_follow_up_send(
    request: SendReservationRequest,
    current_account: Annotated[CurrentAccount, Depends(get_current_account)],
    service: Annotated[FollowUpReportService, Depends(get_follow_up_report_service)],
) -> ApiResponse[SendReservationResponse]:
    """고른 검진 결과의 추적관찰 보고서를 발송 예약한다. 이미 예약했으면 날짜를 바꾼다.

    발송 상태(발송성공 포함)는 보지 않는다.
    하나라도 안 되면 아무것도 예약하지 않는다. 아래 순서로 보고 details 에 번호를 담는다.
    발송 상태·발송일·등록(수정)일시·작성자를 바꾸고 상태 이력에 발송예약 줄을 남긴다.
    서버가 이미 보내기 시작한 예약은 날짜를 바꿀 수 없다.

    - 400 VALIDATION_ERROR: 번호가 없음, 발송일이 오늘이거나 지남
    - 404 CHECKUP_RESULT_NOT_FOUND: 없는 검진 결과 (details 에 checkupResultIds)
    - 403 CENTER_ACCESS_DENIED: 다룰 수 없는 센터의 결과 (details 에 checkupResultIds)
    - 409 FOLLOW_UP_SEND_ALREADY_PROCESSING: 이미 발송 처리 중 (details 에 checkupResultIds)
    """
    return ok(await service.reserve_send(request, current_account))


@router.post(
    "/{checkupResultId}/send-reservation/cancel",
    response_model=ApiResponse[SendStateResponse],
    status_code=status.HTTP_200_OK,
    summary="추적관찰 보고서 발송 예약 취소",
)
async def cancel_follow_up_send(
    checkup_result_id: Annotated[int, Path(alias="checkupResultId", description="검진 결과 번호")],
    current_account: Annotated[CurrentAccount, Depends(get_current_account)],
    service: Annotated[FollowUpReportService, Depends(get_follow_up_report_service)],
) -> ApiResponse[SendStateResponse]:
    """발송예약이거나 발송실패(재시도)인 추적관찰 보고서를 발송취소로 바꾸고 발송일을 비운다.

    본문은 없다. 발송실패(재시도)를 취소하면 다시 시도하지 않는다.

    등록(수정)일시·작성자를 바꾸고 상태 이력에 발송취소 줄을 남긴다.

    - 404 CHECKUP_RESULT_NOT_FOUND: 없는 검진 결과
    - 403 CENTER_ACCESS_DENIED: 다룰 수 없는 센터의 결과
    - 409 FOLLOW_UP_SEND_NOT_RESERVED: 발송예약도 발송실패(재시도)도 아님
    - 409 FOLLOW_UP_SEND_ALREADY_PROCESSING: 이미 발송 처리 중 (details 에 checkupResultIds)
    """
    return ok(await service.cancel_send(checkup_result_id, current_account))
