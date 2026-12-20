from typing import Annotated

from fastapi import APIRouter, Depends, Path, status

from app.ai_summaries.dependencies import get_ai_summary_service, verify_ai_callback_key
from app.ai_summaries.schemas import (
    AiEvaluationCallbackResponse,
    AiEvaluationFailureRequest,
    AiEvaluationRegenerateResponse,
    AiEvaluationSuccessRequest,
    AiSummaryCallbackRequest,
    AiSummaryCallbackResponse,
    AiSummaryRegenerateResponse,
)
from app.ai_summaries.service import AiSummaryService
from app.auth.dependencies import get_current_account
from app.auth.schemas import CurrentAccount
from app.core.responses import ApiResponse, ok
from app.enums.checkup_results import SummaryKind
from app.integrations.innerpink.callbacks import InnerpinkCallbackRoute

# AI 서버(이너핑크)가 부르는 콜백. 주소·본문·응답·오류는 기존과 같다 (ADR 0022, 2026-12-18 결정).
# envelope 로 감싸지 않고 기존 응답 모양을 그대로 준다. 콜백 키로만 부를 수 있다.
router = APIRouter(
    prefix="/result/dispatch",
    tags=["AI 콜백"],
    dependencies=[Depends(verify_ai_callback_key)],
    route_class=InnerpinkCallbackRoute,
)

_ResultKey = Annotated[str, Path(max_length=36, description="검진결과 KEY")]


@router.put(
    "/{result_key}/callback/primary",
    response_model=AiSummaryCallbackResponse,
    status_code=status.HTTP_200_OK,
    summary="AI 처음 소견 콜백",
)
async def receive_primary_summary(
    result_key: _ResultKey,
    request: AiSummaryCallbackRequest,
    service: Annotated[AiSummaryService, Depends(get_ai_summary_service)],
) -> AiSummaryCallbackResponse:
    """AI 가 처음 만든 소견을 받는다. 소견을 한 줄 더하고 소견생성완료로 바꾼다.

    소견이 비어 있으면 소견생성실패로 바꾼다. 소견생성중·소견생성실패가 아니면 바꾸지 않고
    지금 상태를 돌려준다. 오류 본문은 기존과 같은 {"status", "msg", "detail", "code"} 다.

    - 401 4010001: x-adoc-api-key 가 없거나 틀림
    - 404 4040047: 없는 검진 결과 키
    - 400 4000206: 처음 소견이 이미 있음
    - 422: 본문에 summary 가 없음 (기존 FastAPI 기본 모양)
    """
    return await service.receive_summary(result_key, SummaryKind.AI_PRIMARY, request.summary)


@router.put(
    "/{result_key}/callback/secondary",
    response_model=AiSummaryCallbackResponse,
    status_code=status.HTTP_200_OK,
    summary="AI 다시 만든 소견 콜백",
)
async def receive_secondary_summary(
    result_key: _ResultKey,
    request: AiSummaryCallbackRequest,
    service: Annotated[AiSummaryService, Depends(get_ai_summary_service)],
) -> AiSummaryCallbackResponse:
    """AI 가 다시 만든 소견을 받는다. 처리와 오류는 처음 소견 콜백과 같다 (400 4000206 은 없음)."""
    return await service.receive_summary(result_key, SummaryKind.AI_SECONDARY, request.summary)


@router.put(
    "/{result_key}/callback/failure",
    response_model=AiSummaryCallbackResponse,
    status_code=status.HTTP_200_OK,
    summary="AI 소견 생성 실패 콜백",
)
async def receive_summary_failure(
    result_key: _ResultKey,
    service: Annotated[AiSummaryService, Depends(get_ai_summary_service)],
) -> AiSummaryCallbackResponse:
    """AI 가 소견을 만들지 못했다. 소견생성실패로 바꾼다. 본문은 읽지 않는다.

    오류는 처음 소견 콜백과 같다 (400·422 는 없음).
    """
    return await service.receive_failure(result_key)


# AI 서버가 부르는 유소견 판정 콜백. 종합소견 콜백과 같이 기존 주소·본문·응답·오류를 그대로 쓴다.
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
    """AI 가 판정한 유소견을 받는다. 판정 결과를 통째로 바꾸고 분류 성공으로 바꾼다.

    항목이 모두 판정 실패(level null)면 분류실패다. 최신 요청이 아니거나 검토 확정 뒤면
    저장하지 않고 지금 상태를 돌려준다.
    오류 본문은 기존과 같은 {"status", "msg", "detail", "code"} 다.

    - 401 4010001: x-adoc-api-key 가 없거나 틀림
    - 404 4040047: 없는 검진 결과 키
    - 404 4040012: 없는 소검사 코드
    - 422: 본문 형식이 틀림 (기존 FastAPI 기본 모양)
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
    """AI 가 유소견을 판정하지 못했다. 분류실패로 바꾼다. 오류는 성공 콜백과 같다 (4040012 없음)."""
    return await service.receive_evaluation_failure(request)


# 관리 화면이 부르는 종합소견 재생성. 로그인한 계정으로 부른다.
regeneration_router = APIRouter(prefix="/checkup-results", tags=["검진 결과"])


@regeneration_router.post(
    "/{checkupResultId}/summary/regeneration",
    response_model=ApiResponse[AiSummaryRegenerateResponse],
    status_code=status.HTTP_200_OK,
    summary="종합소견 재생성",
)
async def regenerate_summary(
    checkup_result_id: Annotated[int, Path(alias="checkupResultId")],
    current_account: Annotated[CurrentAccount, Depends(get_current_account)],
    service: Annotated[AiSummaryService, Depends(get_ai_summary_service)],
) -> ApiResponse[AiSummaryRegenerateResponse]:
    """AI 서버에 종합소견을 다시 만들어 달라고 보내고 소견생성중으로 바꾼다.

    소견생성완료·소견생성실패는 바로, 소견생성중은 마지막으로 보낸 지 10분, 등록완료는 진행 상태를
    만든 지 10분이 지나야 한다. 누른 계정을 상태 이력의 변경자로 남긴다.

    - 403 CENTER_ACCESS_DENIED: 다룰 수 없는 센터의 결과
    - 404 CHECKUP_RESULT_NOT_FOUND: 없는 결과
    - 409 AI_SUMMARY_REGENERATE_NOT_ALLOWED: 종합소견 확정이거나 10분이 지나지 않음
      (details 에 summaryState, 10분 안이면 retryAvailableAt)
    - 502 AI_SUMMARY_REQUEST_FAILED: AI 서버에 보내지 못함. 상태는 그대로다
    """
    return ok(await service.regenerate_summary(checkup_result_id, current_account))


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
    """AI 서버에 유소견을 다시 판정해 달라고 보내고 분류중으로 바꾼다.

    검토 확정 전이면 언제든 보낼 수 있다. 누른 계정을 유소견 이력의 변경자로 남긴다.

    - 403 CENTER_ACCESS_DENIED: 다룰 수 없는 센터의 결과
    - 404 CHECKUP_RESULT_NOT_FOUND: 없는 결과
    - 409 AI_EVALUATION_REGENERATE_NOT_ALLOWED: 검토 확정·발송 중·모두 발송
      (details 에 evaluationState)
    - 502 AI_EVALUATION_REQUEST_FAILED: AI 서버에 보내지 못함. 상태는 그대로다
    """
    return ok(await service.regenerate_evaluation(checkup_result_id, current_account))
