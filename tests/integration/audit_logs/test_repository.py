"""AuditLogRepository 통합 테스트 — 실제 MySQL 에 저장되는 값을 본다."""

from dataclasses import replace

import pytest
from fastapi import FastAPI
from tortoise.exceptions import IntegrityError, OperationalError

from app.audit_logs.repository import AuditLogRepository
from app.audit_logs.schemas import SYSTEM_ACTOR, AuditActor, AuditLogCreateData
from app.db.models import Account, AuditLog
from app.enums.audit_logs import AuditAction, AuditActorType, AuditReason, AuditTargetType
from tests.factories.accounts import create_account
from tests.factories.audit_logs import build_audit_entry


@pytest.fixture
def repository(app: FastAPI) -> AuditLogRepository:
    # app fixture 가 DB 연결 풀을 열어 둔다.
    return AuditLogRepository()


async def test_create_audit_log_account_actor_saves_all_fields(
    repository: AuditLogRepository,
) -> None:
    account = await create_account()
    actor = AuditActor(
        account_id=account.id, name="홍길동", actor_type=AuditActorType.USER, center_id=7
    )
    entry = replace(
        build_audit_entry(actor=actor, action=AuditAction.LOGIN_SUCCEEDED),
        reason=AuditReason.NEW_LOGIN,
        login_email="kim@kindoc.care",
        before_value={"is_active": True},
        after_value={"is_active": False},
    )

    await repository.create_audit_log(AuditLogCreateData(entry=entry, request_id="r" * 128))

    saved = await AuditLog.get()
    assert (saved.actor_account_id, saved.actor_name, saved.actor_type, saved.center_id) == (
        account.id,
        "홍길동",
        AuditActorType.USER,
        7,
    )
    assert (saved.action, saved.target_type, saved.target_id) == (
        AuditAction.LOGIN_SUCCEEDED,
        AuditTargetType.ACCOUNT,
        "5",
    )
    assert (saved.reason, saved.login_email) == ("NEW_LOGIN", "kim@kindoc.care")
    assert (saved.before_value, saved.after_value) == ({"is_active": True}, {"is_active": False})
    assert (saved.ip_address, saved.user_agent, saved.request_id) == (
        "203.0.113.7",
        "Mozilla/5.0",
        "r" * 128,
    )
    assert saved.created_at is not None


async def test_create_audit_log_system_actor_saves_empty_actor(
    repository: AuditLogRepository,
) -> None:
    entry = replace(
        build_audit_entry(actor=SYSTEM_ACTOR, action=AuditAction.LOGIN_FAILED, target_id=None),
        reason=AuditReason.UNKNOWN_EMAIL,
        login_email="nobody@kindoc.care",
    )

    await repository.create_audit_log(AuditLogCreateData(entry=entry, request_id=None))

    saved = await AuditLog.get()
    assert (saved.actor_account_id, saved.actor_name, saved.actor_type) == (
        None,
        None,
        AuditActorType.SYSTEM,
    )
    assert (saved.target_id, saved.request_id) == (None, None)


async def test_create_audit_log_unknown_actor_account_raises_integrity_error(
    repository: AuditLogRepository,
) -> None:
    actor = AuditActor(
        account_id=999_999, name="홍길동", actor_type=AuditActorType.ADMIN, center_id=None
    )

    with pytest.raises(IntegrityError):
        await repository.create_audit_log(
            AuditLogCreateData(entry=build_audit_entry(actor=actor), request_id=None)
        )


async def test_delete_account_with_audit_log_is_restricted(
    repository: AuditLogRepository,
) -> None:
    # 기록이 가리키는 계정은 지울 수 없다.
    account = await create_account()
    actor = AuditActor(
        account_id=account.id, name="홍길동", actor_type=AuditActorType.ADMIN, center_id=None
    )
    await repository.create_audit_log(
        AuditLogCreateData(entry=build_audit_entry(actor=actor), request_id=None)
    )

    with pytest.raises((IntegrityError, OperationalError)):
        await Account.filter(id=account.id).delete()
