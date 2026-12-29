from typing import Annotated

from fastapi import APIRouter, Depends, Path, status

from app.auth.dependencies import get_current_account
from app.auth.schemas import CurrentAccount
from app.core.responses import ApiResponse, ok
from app.evaluations.dependencies import get_evaluation_service
from app.evaluations.schemas import (
    EvaluationSendScheduleCancelRequest,
    EvaluationSendScheduleCancelResponse,
    EvaluationSendScheduleLogItem,
)
from app.evaluations.service import EvaluationService

router = APIRouter(prefix="/checkup-results", tags=["유소견 현황"])


@router.post(
    "/{checkupResultId}/evaluations/{evaluationId}/send-schedule/cancel",
    response_model=ApiResponse[EvaluationSendScheduleCancelResponse],
    status_code=status.HTTP_200_OK,
    summary="유소견 발송 예약 취소",
)
async def cancel_evaluation_send_schedule(
    checkup_result_id: Annotated[int, Path(alias="checkupResultId", description="검진 결과 번호")],
    evaluation_id: Annotated[int, Path(alias="evaluationId", description="판정 번호")],
    current_account: Annotated[CurrentAccount, Depends(get_current_account)],
    service: Annotated[EvaluationService, Depends(get_evaluation_service)],
    request: EvaluationSendScheduleCancelRequest | None = None,
) -> ApiResponse[EvaluationSendScheduleCancelResponse]:
    """판정 하나의 발송 예약을 취소한다. 추적 설정은 그대로 둔다.

    본문은 빼도 된다. 예약 번호를 보내면 지금 예약과 같을 때만 취소한다.
    성공·실패로 끝난 발송은 취소하지 않는다. 취소한 뒤 유소견 상태를 다시 정한다.

    - 403 CENTER_ACCESS_DENIED: 다룰 수 없는 센터의 결과
    - 404 CHECKUP_RESULT_NOT_FOUND: 없는 검진 결과
    - 404 EVALUATION_NOT_FOUND: 이 결과에 없는 판정
    - 409 EVALUATION_NOT_SCHEDULABLE: 분류가 끝나지 않음
    - 409 EVALUATION_SEND_NOT_RESERVED: 취소할 예약이 없음
    - 409 EVALUATION_SEND_SCHEDULE_CHANGED: 화면이 본 예약과 지금 예약이 다름
    - 409 EVALUATION_SEND_ALREADY_PROCESSING: 이미 발송 처리 중
    """
    return ok(
        await service.cancel_send_schedule(
            checkup_result_id,
            evaluation_id,
            request or EvaluationSendScheduleCancelRequest(),
            current_account,
        )
    )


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
