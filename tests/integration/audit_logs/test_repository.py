"""AuditLogRepository 통합 테스트 — 실제 MySQL 에 저장되는지 본다."""

from datetime import UTC, datetime

import pytest
from fastapi import FastAPI

from app.audit_logs.repository import AuditLogRepository
from app.audit_logs.schemas import AuditEntry, AuditLogCreateData
from app.db.models import AuditLog
from app.enums.audit_logs import AuditEvent, AuditReason
from tests.factories.accounts import create_account


@pytest.fixture
def repository(app: FastAPI) -> AuditLogRepository:
    return AuditLogRepository()


async def test_create_audit_log_saves_all_fields(repository: AuditLogRepository) -> None:
    actor = await create_account(email="admin@example.com")
    target = await create_account(email="user@example.com")
    occurred_at = datetime.now(UTC).replace(microsecond=0)

    await repository.create_audit_log(
        AuditLogCreateData(
            entry=AuditEntry(
                event=AuditEvent.LOGIN_REJECTED,
                reason=AuditReason.ACCOUNT_STOPPED,
                actor_account_id=actor.id,
                target_account_id=target.id,
                login_email="user@example.com",
                ip_address="10.0.0.1",
                user_agent="test-agent",
            ),
            request_id="request-1",
            occurred_at=occurred_at,
        )
    )

    saved = await AuditLog.get(target_account_id=target.id)
    assert (saved.event, saved.reason) == (AuditEvent.LOGIN_REJECTED, AuditReason.ACCOUNT_STOPPED)
    assert (saved.actor_account_id, saved.login_email) == (actor.id, "user@example.com")
    assert (saved.ip_address, saved.user_agent) == ("10.0.0.1", "test-agent")
    assert (saved.request_id, saved.occurred_at) == ("request-1", occurred_at)


def test_repository_has_no_update_or_delete() -> None:
    # 감사 기록은 추가만 한다 (AU-03)
    methods = [name for name in dir(AuditLogRepository) if not name.startswith("_")]

    assert methods == ["create_audit_log"]
