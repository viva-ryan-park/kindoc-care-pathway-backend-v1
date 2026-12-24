from typing import Annotated

from fastapi import Depends

from app.core.config import Settings, get_settings
from app.examinee_reports.repository import ExamineeReportRepository
from app.examinee_reports.service import ExamineeReportService
from app.integrations.portone.client import PortoneClient
from app.integrations.portone.dependencies import get_portone_client


def get_examinee_report_repository() -> ExamineeReportRepository:
    return ExamineeReportRepository()


def get_examinee_report_service(
    repository: Annotated[ExamineeReportRepository, Depends(get_examinee_report_repository)],
    portone_client: Annotated[PortoneClient, Depends(get_portone_client)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> ExamineeReportService:
    return ExamineeReportService(
        repository,
        portone_client,
        token_secret=settings.jwt_secret.get_secret_value(),
        session_seconds=settings.examinee_session_seconds,
        is_local_verification_enabled=settings.examinee_local_verification_enabled,
    )
