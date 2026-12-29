import hmac
from typing import Annotated

from fastapi import Depends, Security
from fastapi.security import APIKeyHeader
from loguru import logger

from app.ai_summaries.exceptions import AiCallbackUnauthorizedError
from app.ai_summaries.repository import AiSummaryRepository
from app.ai_summaries.service import AiSummaryService
from app.checkup_centers.dependencies import get_checkup_center_service
from app.checkup_centers.service import CheckupCenterService
from app.core.config import Settings, get_settings
from app.core.context import get_client_ip
from app.evaluation_ai_retries.dependencies import get_evaluation_ai_retry_service
from app.evaluation_ai_retries.service import EvaluationAiRetryService
from app.evaluation_classifications.dependencies import get_evaluation_classification_service
from app.evaluation_classifications.service import EvaluationClassificationService
from app.integrations.innerpink.client import InnerpinkClient
from app.integrations.innerpink.dependencies import get_innerpink_client


def get_ai_summary_repository() -> AiSummaryRepository:
    return AiSummaryRepository()


def get_ai_summary_service(
    repository: Annotated[AiSummaryRepository, Depends(get_ai_summary_repository)],
    innerpink_client: Annotated[InnerpinkClient, Depends(get_innerpink_client)],
    center_service: Annotated[CheckupCenterService, Depends(get_checkup_center_service)],
    classification_service: Annotated[
        EvaluationClassificationService, Depends(get_evaluation_classification_service)
    ],
    retry_service: Annotated[EvaluationAiRetryService, Depends(get_evaluation_ai_retry_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AiSummaryService:
    return AiSummaryService(
        repository,
        innerpink_client,
        center_service,
        classification_service,
        retry_service,
        settings.ai_user_key_secret.get_secret_value(),
    )


_CALLBACK_KEY_HEADER = APIKeyHeader(
    name="x-adoc-api-key",
    scheme_name="AiCallbackKey",
    description="AI 서버 콜백 키. 콜백 주소에서만 통한다",
    auto_error=False,
)


def verify_ai_callback_key(
    api_key: Annotated[str | None, Security(_CALLBACK_KEY_HEADER)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    """AI 서버 콜백 키를 확인한다. 없거나 틀리면 401.

    콜백 주소에만 단다. 관리자 토큰(Authorization)은 보지 않으므로 콜백을 부를 수 없고,
    이 키로는 다른 API 를 부를 수 없다. 비교는 시각으로 값을 알아낼 수 없게 한다.
    """
    expected = settings.ai_callback_api_key.get_secret_value().encode()
    if api_key is None or not hmac.compare_digest(api_key.encode(), expected):
        # 키 값은 남기지 않는다. 보낸 곳만
        logger.warning("ai_callback_auth_failed", ip_address=get_client_ip())
        raise AiCallbackUnauthorizedError()
