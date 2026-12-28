from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Path, Query, Response, status

from app.auth.dependencies import get_client_info, get_current_account
from app.auth.schemas import ClientInfo, CurrentAccount
from app.core.responses import ApiResponse, ok
from app.evaluations.dependencies import get_evaluation_service
from app.evaluations.schemas import (
    EvaluationConfirmRequest,
    EvaluationDetailResponse,
    EvaluationFilterQuery,
    EvaluationListQuery,
    EvaluationListResponse,
    EvaluationSendScheduleLogItem,
    EvaluationSendScheduleRequest,
    EvaluationSendScheduleResponse,
    EvaluationStateLogItem,
)
from app.evaluations.service import EvaluationService

router = APIRouter(prefix="/evaluations", tags=["유소견 현황"])
# 검진 결과 한 건의 유소견. 주소가 검진 결과 아래에 있다.
checkup_result_router = APIRouter(prefix="/checkup-results", tags=["유소견 현황"])


@router.get(
    "",
    response_model=ApiResponse[EvaluationListResponse],
    status_code=status.HTTP_200_OK,
    summary="유소견 현황 목록",
)
async def list_evaluations(
    query: Annotated[EvaluationListQuery, Query()],
    current_account: Annotated[CurrentAccount, Depends(get_current_account)],
    client: Annotated[ClientInfo, Depends(get_client_info)],
    service: Annotated[EvaluationService, Depends(get_evaluation_service)],
) -> ApiResponse[EvaluationListResponse]:
    """유소견 상태 순(결과등록 → 분류중 → 분류 성공 → 분류실패 → 검토 확정 → 발송 중 → 모두 발송),
    등록(수정)일시 최근 순.

    판정 결과는 AI 가 판정한 항목만 넣는다. 발송 현황은 검사항목마다 가장 나중 예약 줄로 센다.
    소분류 코드를 고르면 그 가운데 하나라도 높음(HIGH) 판정인 결과만 본다.
    병원 담당자는 접근 범위 안의 운영 센터만 본다. 병원코드를 고르면 그 안에서 겹치는 센터만 본다.
    기간을 주지 않으면 최근 90일(KST)이다.
    유소견 상태별 건수는 유소견 상태 필터를 뺀 같은 조건으로 센다.
    검색어(이름·생년월일)를 넣은 조회만 열람 기록(SEARCH)을 남긴다.

    - 400 VALIDATION_ERROR: 시작일이 종료일보다 늦음, 모르는 값
    """
    return ok(await service.list_evaluations(query, current_account, client))


@checkup_result_router.get(
    "/{checkupResultId}/evaluations",
    response_model=ApiResponse[EvaluationDetailResponse],
    status_code=status.HTTP_200_OK,
    summary="유소견 판정 조회",
)
async def get_evaluations(
    checkup_result_id: Annotated[int, Path(alias="checkupResultId", description="검진 결과 번호")],
    current_account: Annotated[CurrentAccount, Depends(get_current_account)],
    client: Annotated[ClientInfo, Depends(get_client_info)],
    service: Annotated[EvaluationService, Depends(get_evaluation_service)],
) -> ApiResponse[EvaluationDetailResponse]:
    """검사항목별 판정과 발송 정보, 유소견 상태와 마지막 상태 변경 시각.

    판정은 AI 가 판정한 항목만 넣는다. 발송 정보는 그 항목의 가장 나중 예약 줄이고,
    예약한 적이 없으면 null 이다. 볼 때마다 열람 기록(VIEW)을 남긴다.
    병원 담당자는 접근 범위 안의 운영 센터만 본다.

    - 404 CHECKUP_RESULT_NOT_FOUND: 없는 검진 결과
    - 403 CENTER_ACCESS_DENIED: 다룰 수 없는 센터의 결과
    """
    return ok(await service.get_evaluations(checkup_result_id, current_account, client))


@checkup_result_router.get(
    "/{checkupResultId}/evaluation/state-logs",
    response_model=ApiResponse[list[EvaluationStateLogItem]],
    status_code=status.HTTP_200_OK,
    summary="유소견 상태 이력",
)
async def list_evaluation_state_logs(
    checkup_result_id: Annotated[int, Path(alias="checkupResultId", description="검진 결과 번호")],
    current_account: Annotated[CurrentAccount, Depends(get_current_account)],
    service: Annotated[EvaluationService, Depends(get_evaluation_service)],
) -> ApiResponse[list[EvaluationStateLogItem]]:
    """유소견 상태가 바뀐 이력. 최신순이고 이력이 없으면 빈 목록이다.

    병원 담당자가 보면 다룰 수 있는 센터의 병원 담당자가 아닌 변경자(관리자 등)는 null 이다.
    수검자 개인정보가 없어 열람 기록은 남기지 않는다.

    - 404 CHECKUP_RESULT_NOT_FOUND: 없는 검진 결과
    - 403 CENTER_ACCESS_DENIED: 다룰 수 없는 센터의 결과
    """
    return ok(await service.list_state_logs(checkup_result_id, current_account))


@checkup_result_router.post(
    "/{checkupResultId}/evaluation",
    response_model=ApiResponse[EvaluationDetailResponse],
    status_code=status.HTTP_200_OK,
    summary="유소견 판정 수정·검토 확정",
)
async def confirm_evaluation(
    checkup_result_id: Annotated[int, Path(alias="checkupResultId", description="검진 결과 번호")],
    request: EvaluationConfirmRequest,
    current_account: Annotated[CurrentAccount, Depends(get_current_account)],
    service: Annotated[EvaluationService, Depends(get_evaluation_service)],
) -> ApiResponse[EvaluationDetailResponse]:
    """보낸 항목의 판정 등급을 고치고 검토 확정한다. 응답은 판정 조회와 같은 모양이다.

    분류 성공·검토 확정·발송 중·모두 발송에서 확정한다. 확정한 계정이 작성자가 되고,
    확정할 때마다 상태 이력을 남긴다. 발송 예약이 있으면 확정 뒤 그 예약에 맞춰
    발송 중·모두 발송으로 다시 정한다.

    - 400 EVALUATION_ITEM_NOT_FOUND: 판정 항목에 없는 소분류 코드
    - 403 CENTER_ACCESS_DENIED: 다룰 수 없는 센터의 결과
    - 404 CHECKUP_RESULT_NOT_FOUND: 없는 검진 결과
    - 409 EVALUATION_NOT_CONFIRMABLE: 확정할 수 없는 유소견 상태
    """
    return ok(await service.confirm_evaluation(checkup_result_id, request, current_account))


@checkup_result_router.post(
    "/{checkupResultId}/evaluations/{evaluationId}/send-schedule",
    response_model=ApiResponse[EvaluationSendScheduleResponse],
    status_code=status.HTTP_200_OK,
    summary="유소견 발송일 지정·변경",
)
async def set_evaluation_send_schedule(
    checkup_result_id: Annotated[int, Path(alias="checkupResultId", description="검진 결과 번호")],
    evaluation_id: Annotated[int, Path(alias="evaluationId", description="판정 번호")],
    request: EvaluationSendScheduleRequest,
    current_account: Annotated[CurrentAccount, Depends(get_current_account)],
    service: Annotated[EvaluationService, Depends(get_evaluation_service)],
) -> ApiResponse[EvaluationSendScheduleResponse]:
    """판정 하나의 발송일을 지정한다. 예약 중이면 그 예약을 취소하고 새로 예약한다.

    검토 확정·발송 중·모두 발송에서 정한다. 운영은 내일부터, 그 밖의 환경은 오늘부터 고른다.
    정한 뒤 유소견 상태를 다시 정한다 (예약 없음 검토 확정, 발송일을 지정한 적 있는
    항목이 모두 성공이면 모두 발송, 그 밖 발송 중).

    - 400 EVALUATION_SEND_DATE_INVALID: 고를 수 없는 날 (details 에 가장 이른 날)
    - 403 CENTER_ACCESS_DENIED: 다룰 수 없는 센터의 결과
    - 404 CHECKUP_RESULT_NOT_FOUND: 없는 검진 결과
    - 404 EVALUATION_NOT_FOUND: 이 결과에 없는 판정 (재분류로 바뀐 옛 번호 포함)
    - 409 EVALUATION_NOT_SCHEDULABLE: 검토 확정 전
    - 409 EVALUATION_SEND_ALREADY_PROCESSING: 지금 예약이 이미 발송 처리 중
    """
    return ok(
        await service.set_send_schedule(checkup_result_id, evaluation_id, request, current_account)
    )


@checkup_result_router.post(
    "/{checkupResultId}/evaluations/{evaluationId}/send-schedule/cancel",
    response_model=ApiResponse[EvaluationSendScheduleResponse],
    status_code=status.HTTP_200_OK,
    summary="유소견 발송 예약 취소",
)
async def cancel_evaluation_send_schedule(
    checkup_result_id: Annotated[int, Path(alias="checkupResultId", description="검진 결과 번호")],
    evaluation_id: Annotated[int, Path(alias="evaluationId", description="판정 번호")],
    current_account: Annotated[CurrentAccount, Depends(get_current_account)],
    service: Annotated[EvaluationService, Depends(get_evaluation_service)],
) -> ApiResponse[EvaluationSendScheduleResponse]:
    """판정 하나의 예약 중이거나 다시 시도할 발송을 취소한다.

    성공·실패로 끝난 발송은 취소하지 않는다.

    취소한 뒤 유소견 상태를 다시 정한다.

    - 403 CENTER_ACCESS_DENIED: 다룰 수 없는 센터의 결과
    - 404 CHECKUP_RESULT_NOT_FOUND: 없는 검진 결과
    - 404 EVALUATION_NOT_FOUND: 이 결과에 없는 판정
    - 409 EVALUATION_NOT_SCHEDULABLE: 검토 확정 전
    - 409 EVALUATION_SEND_NOT_RESERVED: 취소할 발송이 없음
    - 409 EVALUATION_SEND_ALREADY_PROCESSING: 이미 발송 처리 중
    """
    return ok(await service.cancel_send_schedule(checkup_result_id, evaluation_id, current_account))


@checkup_result_router.get(
    "/{checkupResultId}/evaluation/send-schedule-logs",
    response_model=ApiResponse[list[EvaluationSendScheduleLogItem]],
    status_code=status.HTTP_200_OK,
    summary="유소견 발송 예약 이력",
)
async def list_evaluation_send_schedule_logs(
    checkup_result_id: Annotated[int, Path(alias="checkupResultId", description="검진 결과 번호")],
    current_account: Annotated[CurrentAccount, Depends(get_current_account)],
    service: Annotated[EvaluationService, Depends(get_evaluation_service)],
) -> ApiResponse[list[EvaluationSendScheduleLogItem]]:
    """예약 한 번을 등록 사건과 끝난 사건으로 펼친 이력. 최신순이다.

    끝난 사건은 발송 성공·실패·재시도할 실패·취소다.

    날짜를 바꾸면 옛 예약의 취소와 새 예약의 등록 두 줄로 남는다.
    등록한 사람은 등록 사건에만 넣는다. 병원 담당자가 보면 다룰 수 있는 센터의
    병원 담당자가 아닌 등록자(관리자 등)는 null 이다. 열람 기록은 남기지 않는다.

    - 404 CHECKUP_RESULT_NOT_FOUND: 없는 검진 결과
    - 403 CENTER_ACCESS_DENIED: 다룰 수 없는 센터의 결과
    """
    return ok(await service.list_send_schedule_logs(checkup_result_id, current_account))


@router.get(
    "/download",
    response_class=Response,
    status_code=status.HTTP_200_OK,
    summary="유소견 현황 CSV 내려받기",
    responses={200: {"content": {"text/csv": {}}, "description": "유소견현황_날짜.csv"}},
)
async def download_evaluations(
    query: Annotated[EvaluationFilterQuery, Query()],
    current_account: Annotated[CurrentAccount, Depends(get_current_account)],
    client: Annotated[ClientInfo, Depends(get_client_info)],
    service: Annotated[EvaluationService, Depends(get_evaluation_service)],
) -> Response:
    """목록과 같은 조건의 유소견 현황을 CSV 파일로 바로 준다. 메일·파일 저장소는 쓰지 않는다.

    유소견 상태를 고르지 않으면 분류 성공·검토 확정·발송 중·모두 발송을 넣는다.
    고르면 그 상태만 넣는다.
    칸은 기본 칸, 판정 그룹마다 한 칸, 기타다. 결과가 없으면 칸 제목만 있는 파일이다.
    병원 담당자는 접근 범위 안의 운영 센터만 받는다. 내려받을 때마다 열람 기록(DOWNLOAD)을 남긴다.

    - 400 VALIDATION_ERROR: 시작일이 종료일보다 늦음, 모르는 조건
    """
    csv_file = await service.download_evaluations(query, current_account, client)
    return Response(
        content=csv_file.content,
        media_type="text/csv; charset=utf-8",
        headers={
            # 한글 파일 이름은 RFC 5987 형식으로 보낸다
            "Content-Disposition": "attachment; filename*=UTF-8''" + quote(csv_file.file_name)
        },
    )
