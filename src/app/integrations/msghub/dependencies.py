from typing import Annotated

from fastapi import Depends

from app.core.config import Settings, get_settings
from app.integrations.msghub.client import MsgHubClient


def get_msghub_client(settings: Annotated[Settings, Depends(get_settings)]) -> MsgHubClient:
    return MsgHubClient(enabled=settings.msghub_database_url is not None)
