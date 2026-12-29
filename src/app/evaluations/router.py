from typing import Annotated

from fastapi import APIRouter, Depends, Path, status

from app.auth.dependencies import get_current_account
from app.auth.schemas import CurrentAccount
from app.core.responses import ApiResponse, ok
from app.evaluations.dependencies import get_evaluation_service
from app.evaluations.schemas import (
    EvaluationConfirmRequest,
    EvaluationConfirmResponse,
    EvaluationSendScheduleLogItem,
    EvaluationSendScheduleRequest,
    EvaluationSendScheduleResponse,
)
from app.evaluations.service import EvaluationService

router = APIRouter(prefix="/checkup-results", tags=["유소견 현황"])


@router.post(
    "/{checkupResultId}/evaluation",
    response_model=ApiResponse[EvaluationConfirmResponse],
    status_code=status.HTTP_200_OK,
    summary="유소견 판정 수정·검토 확정",
)
async def confirm_evaluation(
    checkup_result_id: Annotated[int, Path(alias="checkupResultId", description="검진 결과 번호")],
    request: EvaluationConfirmRequest,
    current_account: Annotated[CurrentAccount, Depends(get_current_account)],
    service: Annotated[EvaluationService, Depends(get_evaluation_service)],
) -> ApiResponse[EvaluationConfirmResponse]:
    """보낸 항목의 판정 등급을 고치고 검토 확정한다.

    분류 성공·검토 확정·발송 중·모두 발송에서 확정한다. 확정한 계정이 작성자가 되고,
    확정할 때마다 상태 이력을 남긴다. 발송 예약이 있으면 확정 뒤 그 예약에 맞춰
    발송 중·모두 발송으로 다시 정한다.

    - 400 EVALUATION_ITEM_NOT_FOUND: 판정 항목에 없는 소분류 코드
    - 403 CENTER_ACCESS_DENIED: 다룰 수 없는 센터의 결과
    - 404 CHECKUP_RESULT_NOT_FOUND: 없는 검진 결과
    - 409 EVALUATION_NOT_CONFIRMABLE: 확정할 수 없는 유소견 상태
    """
    return ok(await service.confirm_evaluation(checkup_result_id, request, current_account))


@router.post(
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


@router.post(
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


@router.get(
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
