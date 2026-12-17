"""AccessLogRepository 통합 테스트 — 실제 MySQL 에 저장되는 값을 본다."""

import pytest
from fastapi import FastAPI
from tortoise.exceptions import IntegrityError, OperationalError

from app.access_logs.repository import AccessLogRepository
from app.access_logs.schemas import AccessEntry, AccessLogCreateData
from app.db.models import AccessLog, Account
from app.enums.access_logs import AccessAction
from app.enums.audit_logs import AuditActorType
from tests.factories.accounts import create_account


@pytest.fixture
def repository(app: FastAPI) -> AccessLogRepository:
    # app fixture 가 DB 연결 풀을 열어 둔다.
    return AccessLogRepository()


def _search(account: Account) -> AccessEntry:
    return AccessEntry(
        action=AccessAction.SEARCH,
        account=account,
        detail={"search": "홍길동", "startDate": "2026-12-01"},
        ip_address="203.0.113.7",
        user_agent="Mozilla/5.0",
    )


async def test_create_access_log_search_saves_all_fields(repository: AccessLogRepository) -> None:
    account = await create_account()

    await repository.create_access_log(
        AccessLogCreateData(
            entry=_search(account),
            actor_type=AuditActorType.USER,
            center_id=7,
            request_id="r" * 128,
        )
    )

    saved = await AccessLog.get()
    assert (saved.account_id, saved.actor_type, saved.center_id, saved.action) == (
        account.id,
        AuditActorType.USER,
        7,
        AccessAction.SEARCH,
    )
    assert saved.checkup_result_id is None
    assert saved.detail == {"search": "홍길동", "startDate": "2026-12-01"}
    assert (saved.ip_address, saved.user_agent, saved.request_id) == (
        "203.0.113.7",
        "Mozilla/5.0",
        "r" * 128,
    )
    assert saved.created_at is not None


async def test_create_access_log_view_saves_checkup_result_without_detail(
    repository: AccessLogRepository,
) -> None:
    account = await create_account()
    entry = AccessEntry(action=AccessAction.VIEW, account=account, checkup_result_id=10)

    await repository.create_access_log(
        AccessLogCreateData(
            entry=entry, actor_type=AuditActorType.ADMIN, center_id=None, request_id=None
        )
    )

    saved = await AccessLog.get()
    assert (saved.action, saved.checkup_result_id, saved.detail) == (AccessAction.VIEW, 10, None)
    assert (saved.center_id, saved.ip_address, saved.user_agent, saved.request_id) == (
        None,
        None,
        None,
        None,
    )


async def test_delete_account_with_access_log_is_restricted(
    repository: AccessLogRepository,
) -> None:
    # 기록이 가리키는 계정은 지울 수 없다.
    account = await create_account()
    await repository.create_access_log(
        AccessLogCreateData(
            entry=_search(account), actor_type=AuditActorType.USER, center_id=7, request_id=None
        )
    )

    with pytest.raises((IntegrityError, OperationalError)):
        await Account.filter(id=account.id).delete()
