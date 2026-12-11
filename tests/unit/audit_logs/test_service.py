"""AuditLogService 단위 테스트 — repository 를 mock 으로 바꿔 넘기는 값만 본다."""

from unittest.mock import AsyncMock

import pytest
from pytest_mock import MockerFixture

from app.audit_logs.repository import AuditLogRepository
from app.audit_logs.schemas import AuditLogCreateData
from app.audit_logs.service import AuditLogService
from app.core.context import request_id_var
from tests.factories.audit_logs import build_audit_entry


@pytest.fixture
def repository(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(AuditLogRepository, instance=True)
    return mock


@pytest.fixture
def service(repository: AsyncMock) -> AuditLogService:
    return AuditLogService(repository)


async def test_record_entry_passes_with_request_id(
    service: AuditLogService, repository: AsyncMock
) -> None:
    entry = build_audit_entry()
    token = request_id_var.set("req-1")
    try:
        await service.record(entry)
    finally:
        request_id_var.reset(token)

    repository.create_audit_log.assert_awaited_once_with(
        AuditLogCreateData(entry=entry, request_id="req-1")
    )


async def test_record_long_user_agent_cuts_to_column_length(
    service: AuditLogService, repository: AsyncMock
) -> None:
    await service.record(build_audit_entry(user_agent="a" * 300))

    data = repository.create_audit_log.await_args.args[0]
    assert data.entry.user_agent == "a" * 255


async def test_record_no_user_agent_keeps_none(
    service: AuditLogService, repository: AsyncMock
) -> None:
    await service.record(build_audit_entry(user_agent=None))

    data = repository.create_audit_log.await_args.args[0]
    assert data.entry.user_agent is None


async def test_record_save_fails_raises_error(
    service: AuditLogService, repository: AsyncMock
) -> None:
    # 기록하지 못하면 요청도 실패해야 한다.
    repository.create_audit_log.side_effect = RuntimeError("db down")

    with pytest.raises(RuntimeError):
        await service.record(build_audit_entry())
