from typing import Annotated

from fastapi import Depends

from app.core.config import Settings, get_settings
from app.integrations.innerpink.client import InnerpinkClient
from app.integrations.innerpink.health_ages import HealthAgeClient
from app.integrations.innerpink.preview_tokens import PreviewTokenIssuer


def get_innerpink_client(settings: Annotated[Settings, Depends(get_settings)]) -> InnerpinkClient:
    return InnerpinkClient(
        base_url=settings.innerpink_base_url,
        api_key=settings.innerpink_api_key.get_secret_value(),
        connect_timeout_seconds=settings.innerpink_connect_timeout_seconds,
        read_timeout_seconds=settings.innerpink_read_timeout_seconds,
        retry_count=settings.innerpink_retry_count,
    )


def get_health_age_client(
    settings: Annotated[Settings, Depends(get_settings)],
) -> HealthAgeClient:
    return HealthAgeClient(
        base_url=settings.innerpink_result_page_base_url,
        api_key=settings.innerpink_api_key.get_secret_value(),
        connect_timeout_seconds=settings.innerpink_connect_timeout_seconds,
        read_timeout_seconds=settings.innerpink_read_timeout_seconds,
    )


def get_preview_token_issuer(
    settings: Annotated[Settings, Depends(get_settings)],
) -> PreviewTokenIssuer:
    return PreviewTokenIssuer(
        private_key_pem=settings.innerpink_preview_jwt_private_key.get_secret_value(),
        expires_in_seconds=settings.innerpink_preview_token_seconds,
    )
