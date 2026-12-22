"""AccessLogRepository 통합 테스트 — 실제 MySQL 에 저장되는 값을 본다."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from tortoise.exceptions import IntegrityError, OperationalError

from app.access_logs.repository import AccessLogRepository
from app.access_logs.schemas import (
    AccessEntry,
    AccessLogCreateData,
    AccessReasonCreateData,
    AccessReasonData,
)
from app.db.models import AccessLog, Account
from app.enums.access_logs import AccessAction, AccessReason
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
            reason=None,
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
            entry=entry,
            actor_type=AuditActorType.ADMIN,
            center_id=None,
            request_id=None,
            reason=None,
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
            entry=_search(account),
            actor_type=AuditActorType.USER,
            center_id=7,
            request_id=None,
            reason=None,
        )
    )

    with pytest.raises((IntegrityError, OperationalError)):
        await Account.filter(id=account.id).delete()


_LOGGED_IN_AT = datetime(2026, 12, 22, 1, 2, 3, 456789, tzinfo=UTC)


def _reason_data(
    account: Account, checkup_result_id: int, reason_code: AccessReason, *, logged_in_at: datetime
) -> AccessReasonCreateData:
    return AccessReasonCreateData(
        account_id=account.id,
        checkup_result_id=checkup_result_id,
        logged_in_at=logged_in_at,
        reason=AccessReasonData(reason_code=reason_code, reason_detail=None),
    )


async def test_get_latest_access_reason_returns_latest_of_same_login(
    repository: AccessLogRepository,
) -> None:
    account = await create_account()
    other = await create_account()
    earlier_login = _LOGGED_IN_AT - timedelta(microseconds=1)
    await repository.create_access_reason(
        _reason_data(account, 10, AccessReason.ERROR_CHECK, logged_in_at=_LOGGED_IN_AT)
    )
    await repository.create_access_reason(
        _reason_data(account, 10, AccessReason.CORRECTION_REQUEST, logged_in_at=_LOGGED_IN_AT)
    )
    # 다른 로그인·다른 결과·다른 계정의 사유는 쓰지 않는다.
    await repository.create_access_reason(
        _reason_data(account, 10, AccessReason.ETC, logged_in_at=earlier_login)
    )
    await repository.create_access_reason(
        _reason_data(account, 11, AccessReason.ETC, logged_in_at=_LOGGED_IN_AT)
    )
    await repository.create_access_reason(
        _reason_data(other, 10, AccessReason.ETC, logged_in_at=_LOGGED_IN_AT)
    )

    found = await repository.get_latest_access_reason(account.id, 10, _LOGGED_IN_AT)

    assert found == AccessReasonData(
        reason_code=AccessReason.CORRECTION_REQUEST, reason_detail=None
    )


async def test_get_latest_access_reason_none_registered_returns_none(
    repository: AccessLogRepository,
) -> None:
    account = await create_account()
    await repository.create_access_reason(
        _reason_data(account, 10, AccessReason.ERROR_CHECK, logged_in_at=_LOGGED_IN_AT)
    )

    found = await repository.get_latest_access_reason(
        account.id, 10, _LOGGED_IN_AT + timedelta(microseconds=1)
    )

    assert found is None


async def test_get_logged_in_at_returns_saved_time(repository: AccessLogRepository) -> None:
    account = await create_account()
    await Account.filter(id=account.id).update(logged_in_at=_LOGGED_IN_AT)

    assert await repository.get_logged_in_at(account.id) == _LOGGED_IN_AT
    assert await repository.get_logged_in_at(999999) is None


async def test_create_access_log_with_reason_saves_reason(
    repository: AccessLogRepository,
) -> None:
    account = await create_account()

    await repository.create_access_log(
        AccessLogCreateData(
            entry=AccessEntry(action=AccessAction.VIEW, account=account, checkup_result_id=10),
            actor_type=AuditActorType.ADMIN,
            center_id=None,
            request_id=None,
            reason=AccessReasonData(reason_code=AccessReason.ETC, reason_detail="보험 청구 확인"),
        )
    )

    saved = await AccessLog.get()
    assert (saved.reason_code, saved.reason_detail) == (AccessReason.ETC, "보험 청구 확인")
