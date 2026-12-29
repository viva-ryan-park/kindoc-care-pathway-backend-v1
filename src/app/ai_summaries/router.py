from typing import Annotated

from fastapi import APIRouter, Depends, Path, status

from app.ai_summaries.dependencies import get_ai_summary_service, verify_ai_callback_key
from app.ai_summaries.schemas import (
    AiEvaluationCallbackResponse,
    AiEvaluationFailureRequest,
    AiEvaluationRegenerateResponse,
    AiEvaluationSuccessRequest,
)
from app.ai_summaries.service import AiSummaryService
from app.auth.dependencies import get_current_account
from app.auth.schemas import CurrentAccount
from app.core.responses import ApiResponse, ok
from app.integrations.innerpink.callbacks import InnerpinkCallbackRoute

# AI 서버(이너핑크)가 부르는 유소견 판정 콜백. 주소·본문·응답·오류는 AI 서버에 맞춘다 (ADR 0022).
# envelope 로 감싸지 않고 AI 서버가 받는 응답 모양을 그대로 준다. 콜백 키로만 부를 수 있다.
evaluation_callback_router = APIRouter(
    prefix="/result/evaluation",
    tags=["AI 콜백"],
    dependencies=[Depends(verify_ai_callback_key)],
    route_class=InnerpinkCallbackRoute,
)


@evaluation_callback_router.post(
    "/callback/success",
    response_model=AiEvaluationCallbackResponse,
    status_code=status.HTTP_201_CREATED,
    summary="AI 유소견 판정 성공 콜백",
)
async def receive_evaluation(
    request: AiEvaluationSuccessRequest,
    service: Annotated[AiSummaryService, Depends(get_ai_summary_service)],
) -> AiEvaluationCallbackResponse:
    """AI 가 판정한 유소견을 받는다. 판정 결과를 통째로 바꾸고 분류를 끝낸다.

    이번에 판정하지 못했고 검사값이 그대로인 검사는 앞 판정을 남긴다. 유소견 판정 대상 검사가 모두
    판정 실패(level null)면 분류실패, 아니면 분류 성공이다.
    최신 요청이 아니거나 사람이 확정한 검사가 있으면 저장하지 않고 지금 상태를 돌려준다.
    오류 본문은 {"status", "msg", "detail", "code"} 다.

    - 401 4010001: x-adoc-api-key 가 없거나 틀림
    - 404 4040047: 없는 검진 결과 키
    - 404 4040012: 없는 소검사 코드
    - 422: 본문 형식이 틀림 (FastAPI 기본 모양)
    """
    return await service.receive_evaluation(request)


@evaluation_callback_router.post(
    "/callback/failure",
    response_model=AiEvaluationCallbackResponse,
    status_code=status.HTTP_201_CREATED,
    summary="AI 유소견 판정 실패 콜백",
)
async def receive_evaluation_failure(
    request: AiEvaluationFailureRequest,
    service: Annotated[AiSummaryService, Depends(get_ai_summary_service)],
) -> AiEvaluationCallbackResponse:
    """AI 가 유소견을 판정하지 못했다. 오류는 성공 콜백과 같다 (4040012 없음).

    지금 검사값으로 한 앞 판정이 있으면 그 판정으로 되돌리고, 하나도 없으면 분류실패로 바꾼다.
    분류하는 중이 아니면 바꾸지 않고 지금 상태를 돌려준다.
    """
    return await service.receive_evaluation_failure(request)


# 관리 화면이 부르는 유소견 재판정. 로그인한 계정으로 부른다.
regeneration_router = APIRouter(prefix="/checkup-results", tags=["검진 결과"])


@regeneration_router.post(
    "/{checkupResultId}/evaluation/regeneration",
    response_model=ApiResponse[AiEvaluationRegenerateResponse],
    status_code=status.HTTP_200_OK,
    summary="유소견 재판정",
)
async def regenerate_evaluation(
    checkup_result_id: Annotated[int, Path(alias="checkupResultId")],
    current_account: Annotated[CurrentAccount, Depends(get_current_account)],
    service: Annotated[AiSummaryService, Depends(get_ai_summary_service)],
) -> ApiResponse[AiEvaluationRegenerateResponse]:
    """유소견을 분류중으로 바꾸고 AI 서버에 다시 판정해 달라고 보낸다.

    누른 계정을 유소견 이력의 변경자로 남긴다. 앞 판정으로 잡은 발송 예약은 취소한다.

    - 403 CENTER_ACCESS_DENIED: 다룰 수 없는 센터의 결과
    - 404 CHECKUP_RESULT_NOT_FOUND: 없는 결과
    - 409 AI_EVALUATION_REGENERATE_NOT_ALLOWED: 검토 확정·발송 중·모두 발송이거나,
      확정한 검사나 발송 결과를 기다리는 예약이 있음 (details 에 evaluationState)
    - 502 AI_EVALUATION_REQUEST_FAILED: AI 서버에 보내지 못함. 요청 전 상태로 되돌린다
    """
    return ok(await service.regenerate_evaluation(checkup_result_id, current_account))
