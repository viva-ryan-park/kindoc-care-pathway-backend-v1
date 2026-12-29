from typing import Annotated

from fastapi import APIRouter, Depends, Path, status

from app.auth.dependencies import get_client_info, get_current_account
from app.auth.schemas import ClientInfo, CurrentAccount
from app.core.responses import ApiResponse, ok
from app.evaluation_details.dependencies import get_evaluation_detail_service
from app.evaluation_details.schemas import (
    EvaluationDetailResponse,
    EvaluationReviewRequest,
    EvaluationReviewResponse,
    EvaluationSendScheduleRequest,
    EvaluationSendScheduleResponse,
)
from app.evaluation_details.service import EvaluationDetailService

router = APIRouter(prefix="/checkup-results", tags=["유소견 현황"])


@router.get(
    "/{checkupResultId}/evaluations",
    response_model=ApiResponse[EvaluationDetailResponse],
    status_code=status.HTTP_200_OK,
    summary="유소견 상세",
)
async def get_evaluations(
    checkup_result_id: Annotated[int, Path(alias="checkupResultId", description="검진 결과 번호")],
    current_account: Annotated[CurrentAccount, Depends(get_current_account)],
    client: Annotated[ClientInfo, Depends(get_client_info)],
    service: Annotated[EvaluationDetailService, Depends(get_evaluation_detail_service)],
) -> ApiResponse[EvaluationDetailResponse]:
    """수검자 정보와 검사별 판정, 검토·발송 상태, 안내, 추적 설정.

    유소견 판정 대상 검사만 넣는다. AI 가 판정하지 못한 검사(분류 보류·확인불가)도 넣는다.
    검토 전 검사의 안내와 추적 설정은 지금 확정할 때 쓰일 값이다.
    볼 때마다 열람 기록(VIEW)을 남긴다.
    병원 담당자는 접근 범위 안의 운영 센터만 보고, 다룰 수 있는 센터의 병원 담당자가 아닌
    검토자·수정자(관리자 등)는 null 로 받는다.

    - 404 CHECKUP_RESULT_NOT_FOUND: 없는 검진 결과
    - 403 CENTER_ACCESS_DENIED: 다룰 수 없는 센터의 결과
    - 403 ACCESS_REASON_REQUIRED: 관리자가 열람 사유를 적지 않음
    """
    return ok(await service.get_evaluations(checkup_result_id, current_account, client))


@router.post(
    "/{checkupResultId}/evaluations/review",
    response_model=ApiResponse[EvaluationReviewResponse],
    status_code=status.HTTP_200_OK,
    summary="유소견 검사별 확정·판정 변경",
)
async def review_evaluations(
    checkup_result_id: Annotated[int, Path(alias="checkupResultId", description="검진 결과 번호")],
    request: EvaluationReviewRequest,
    current_account: Annotated[CurrentAccount, Depends(get_current_account)],
    service: Annotated[EvaluationDetailService, Depends(get_evaluation_detail_service)],
) -> ApiResponse[EvaluationReviewResponse]:
    """보낸 검사만 확정하거나 판정을 바꾼다. 하나라도 안 되면 모두 저장하지 않는다.

    확정하면 그때의 방문 전 안내와 추적 설정을 저장한다. 검토한 검사의 판정을 바꾸면 발송 예약을
    취소해 미예약으로 되돌리고, 추적 설정을 새 등급의 기준으로 되돌린다. 직접 고친 안내 문구와
    추가 안내는 남긴다. 분류 보류인 검사는 직접 분류하거나 확인불가(level null)로 닫는다.

    - 400 VALIDATION_ERROR: 검사가 없거나 같은 검사를 두 번 보냄
    - 403 CENTER_ACCESS_DENIED: 다룰 수 없는 센터의 결과
    - 404 CHECKUP_RESULT_NOT_FOUND: 없는 검진 결과
    - 404 EVALUATION_NOT_FOUND: 이 결과에 없는 판정 (재분류로 바뀐 옛 번호 포함)
    - 409 EVALUATION_NOT_CONFIRMABLE: 분류가 끝나지 않음
    - 409 EVALUATION_REVIEW_REJECTED: 확정할 수 없는 검사가 있음. details 에 판정 번호와
      까닭(reason)을 준다. STATE_NOT_READY 검사별 상태가 없음,
      LEVEL_CHANGED 다른 사람이 판정을 바꿈, ALREADY_REVIEWED 이미 검토함,
      LEVEL_EXISTS 판정이 있어 확인불가로 닫을 수 없음, SEND_RESULT_PENDING 발송 결과를 기다림,
      SCHEDULE_CHANGED 다른 사람이 예약을 바꿈, GUIDE_TEXT_CHANGED 안내 문구가 바뀜,
      STANDARD_MISSING 안내 문구나 추적 주기 기준이 없음
    """
    return ok(await service.review_evaluations(checkup_result_id, request, current_account))


@router.post(
    "/{checkupResultId}/evaluations/send-schedules",
    response_model=ApiResponse[EvaluationSendScheduleResponse],
    status_code=status.HTTP_200_OK,
    summary="유소견 발송일 지정·변경",
)
async def schedule_evaluation_sends(
    checkup_result_id: Annotated[int, Path(alias="checkupResultId", description="검진 결과 번호")],
    request: EvaluationSendScheduleRequest,
    current_account: Annotated[CurrentAccount, Depends(get_current_account)],
    service: Annotated[EvaluationDetailService, Depends(get_evaluation_detail_service)],
) -> ApiResponse[EvaluationSendScheduleResponse]:
    """검토를 마친 검사들의 발송일을 지정하거나 바꾼다. 하나라도 안 되면 모두 저장하지 않는다.

    추적 주기를 고르거나 발송일을 직접 지정한다. 고른 값은 추적 설정에도 저장한다. 예약 중이면 그
    예약을 취소하고 새로 예약한다. 발송이 끝난 검사는 판정이 바뀐 경우에만 다시 예약한다.
    같은 수검자에 검토 전 검사가 남아 있어도 예약할 수 있다.

    - 400 VALIDATION_ERROR: 검사가 없거나 같은 검사를 두 번 보냄, 고를 수 없는 주기
    - 400 EVALUATION_SEND_DATE_INVALID: 고를 수 없는 날 (details 에 판정 번호와 가장 이른 날)
    - 403 CENTER_ACCESS_DENIED: 다룰 수 없는 센터의 결과
    - 404 CHECKUP_RESULT_NOT_FOUND: 없는 검진 결과
    - 404 EVALUATION_NOT_FOUND: 이 결과에 없거나 판정이 없는 검사 (재분류로 바뀐 옛 번호 포함)
    - 409 EVALUATION_NOT_SCHEDULABLE: 분류가 끝나지 않음
    - 409 EVALUATION_SCHEDULE_REJECTED: 발송일을 지정할 수 없는 검사가 있음. details 에 판정
      번호와 까닭(reason)을 준다. STATE_NOT_READY 검사별 상태가 없음, NOT_REVIEWED 검토 전,
      SEND_STATUS_CHANGED 다른 사람이 발송 상태를 바꿈, ALREADY_SENT 같은 판정으로 이미 발송,
      LEVEL_CHANGED 다른 사람이 판정을 바꿈, SCHEDULE_CHANGED 다른 사람이 예약을 바꿈,
      FOLLOWUP_CHANGED 추적 설정이 바뀜, STANDARD_MISSING 추적 주기 기준이 없음,
      CYCLE_NOT_ALLOWED 즉시·1개월이 기준 주기가 아님, SEND_DATE_MISMATCH 고른 주기의 발송일이
      아님, SEND_RESULT_PENDING 발송 결과를 기다림
    """
    return ok(await service.schedule_sends(checkup_result_id, request, current_account))
