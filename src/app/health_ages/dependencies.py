from typing import Annotated

from fastapi import Depends

from app.health_ages.repository import HealthAgeRepository
from app.health_ages.service import HealthAgeService
from app.integrations.innerpink.dependencies import get_health_age_client
from app.integrations.innerpink.health_ages import HealthAgeClient


def get_health_age_repository() -> HealthAgeRepository:
    return HealthAgeRepository()


def get_health_age_service(
    repository: Annotated[HealthAgeRepository, Depends(get_health_age_repository)],
    client: Annotated[HealthAgeClient, Depends(get_health_age_client)],
) -> HealthAgeService:
    return HealthAgeService(repository, client)
