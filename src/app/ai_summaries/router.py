from typing import Annotated

from fastapi import APIRouter, Depends, Path, status

from app.ai_summaries.dependencies import get_ai_summary_service, verify_ai_callback_key
from app.ai_summaries.schemas import AiSummaryCallbackRequest, AiSummaryCallbackResponse
from app.ai_summaries.service import AiSummaryService
from app.core.responses import ApiResponse, ok
from app.enums.checkup_results import SummaryKind

# AI 서버(이너핑크)가 부르는 콜백. 주소는 AI 서버와 맞춘 기존 주소 그대로다 (2026-12-18 결정).
# 콜백 키로만 부를 수 있다.
router = APIRouter(
    prefix="/result/dispatch",
    tags=["AI 콜백"],
    dependencies=[Depends(verify_ai_callback_key)],
)

_ResultKey = Annotated[str, Path(alias="resultKey", max_length=36, description="검진 결과 키")]


@router.put(
    "/{resultKey}/callback/primary",
    response_model=ApiResponse[AiSummaryCallbackResponse],
    status_code=status.HTTP_200_OK,
    summary="AI 처음 소견 콜백",
)
async def receive_primary_summary(
    result_key: _ResultKey,
    request: AiSummaryCallbackRequest,
    service: Annotated[AiSummaryService, Depends(get_ai_summary_service)],
) -> ApiResponse[AiSummaryCallbackResponse]:
    """AI 가 처음 만든 소견을 받는다. 소견을 한 줄 더하고 소견생성완료로 바꾼다.

    소견이 비어 있으면 소견생성실패로 바꾼다.

    - 401 AI_CALLBACK_UNAUTHORIZED: x-adoc-api-key 가 없거나 틀림
    - 404 CHECKUP_RESULT_NOT_FOUND: 없는 검진 결과 키
    - 409 AI_SUMMARY_NOT_REQUESTED: 소견생성중·소견생성실패가 아님 (details 에 summaryState)
    """
    return ok(await service.receive_summary(result_key, SummaryKind.AI_PRIMARY, request.summary))


@router.put(
    "/{resultKey}/callback/secondary",
    response_model=ApiResponse[AiSummaryCallbackResponse],
    status_code=status.HTTP_200_OK,
    summary="AI 다시 만든 소견 콜백",
)
async def receive_secondary_summary(
    result_key: _ResultKey,
    request: AiSummaryCallbackRequest,
    service: Annotated[AiSummaryService, Depends(get_ai_summary_service)],
) -> ApiResponse[AiSummaryCallbackResponse]:
    """AI 가 다시 만든 소견을 받는다. 처리와 오류는 처음 소견 콜백과 같다."""
    return ok(await service.receive_summary(result_key, SummaryKind.AI_SECONDARY, request.summary))


@router.put(
    "/{resultKey}/callback/failure",
    response_model=ApiResponse[AiSummaryCallbackResponse],
    status_code=status.HTTP_200_OK,
    summary="AI 소견 생성 실패 콜백",
)
async def receive_summary_failure(
    result_key: _ResultKey,
    service: Annotated[AiSummaryService, Depends(get_ai_summary_service)],
) -> ApiResponse[AiSummaryCallbackResponse]:
    """AI 가 소견을 만들지 못했다. 소견생성실패로 바꾼다. 본문은 읽지 않는다.

    오류는 처음 소견 콜백과 같다.
    """
    return ok(await service.receive_failure(result_key))
