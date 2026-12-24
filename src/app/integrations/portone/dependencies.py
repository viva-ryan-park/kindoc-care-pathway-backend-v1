from typing import Annotated

from fastapi import Depends

from app.core.config import Settings, get_settings
from app.integrations.portone.client import PortoneClient


def get_portone_client(settings: Annotated[Settings, Depends(get_settings)]) -> PortoneClient:
    return PortoneClient(
        api_key=settings.portone_api_key.get_secret_value() if settings.portone_api_key else None,
        api_secret=(
            settings.portone_api_secret.get_secret_value() if settings.portone_api_secret else None
        ),
        connect_timeout_seconds=settings.portone_connect_timeout_seconds,
        read_timeout_seconds=settings.portone_read_timeout_seconds,
        delete_after_read=settings.environment == "prod",
    )
