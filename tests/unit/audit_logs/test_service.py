"""AuditLogService 단위 테스트 — repository 를 mock 으로 바꿔 채우는 값만 본다."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest
from pytest_mock import MockerFixture

from app.audit_logs.repository import AuditLogRepository
from app.audit_logs.schemas import AuditEntry
from app.audit_logs.service import AuditLogService
from app.core.context import request_id_var
from app.enums.audit_logs import AuditEvent, AuditReason


@pytest.fixture
def repository(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(AuditLogRepository, instance=True)
    return mock


@pytest.fixture
def service(repository: AsyncMock) -> AuditLogService:
    return AuditLogService(repository)


async def test_record_entry_adds_request_id_and_time(
    service: AuditLogService, repository: AsyncMock
) -> None:
    entry = AuditEntry(
        event=AuditEvent.LOGIN_FAILED,
        reason=AuditReason.WRONG_CREDENTIAL,
        target_account_id=7,
        login_email="user@example.com",
    )
    token = request_id_var.set("request-1")
    before = datetime.now(UTC)
    try:
        await service.record(entry)
    finally:
        request_id_var.reset(token)

    data = repository.create_audit_log.await_args.args[0]
    assert data.entry == entry
    assert data.request_id == "request-1"
    assert before <= data.occurred_at <= datetime.now(UTC)


async def test_record_outside_request_leaves_request_id_empty(
    service: AuditLogService, repository: AsyncMock
) -> None:
    await service.record(AuditEntry(event=AuditEvent.ACCOUNT_CREATED))

    assert repository.create_audit_log.await_args.args[0].request_id is None


async def test_record_save_failure_propagates(
    service: AuditLogService, repository: AsyncMock
) -> None:
    repository.create_audit_log.side_effect = RuntimeError("db down")

    # 기록하지 못하면 요청도 실패해야 한다 (UC-05)
    with pytest.raises(RuntimeError):
        await service.record(AuditEntry(event=AuditEvent.LOGOUT))
