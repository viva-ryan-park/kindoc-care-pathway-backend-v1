"""AccessLogService 단위 테스트 — repository 를 mock 으로 바꿔 넘기는 값만 본다."""

from unittest.mock import AsyncMock

import pytest
from pytest_mock import MockerFixture

from app.access_logs.repository import AccessLogRepository
from app.access_logs.schemas import AccessEntry, AccessLogCreateData
from app.access_logs.service import AccessLogService
from app.auth.schemas import CurrentAccount
from app.core.context import request_id_var
from app.enums.access_logs import AccessAction
from app.enums.accounts import AccountRole
from app.enums.audit_logs import AuditActorType

_ADMIN = CurrentAccount(
    id=1,
    user_key="0b8f5c1e-3f6a-4d2b-9c7e-1a2b3c4d5e6f",
    name="김관리",
    account_role=AccountRole.ADMIN,
    center_id=None,
    is_account_manager=False,
    is_password_change_required=False,
    is_totp_registered=False,
    is_totp_setup_required=False,
)
_HOSPITAL_USER = _ADMIN.model_copy(
    update={"id": 2, "name": "이담당", "account_role": AccountRole.USER, "center_id": 7}
)


@pytest.fixture
def repository(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(AccessLogRepository, instance=True)
    return mock


@pytest.fixture
def service(repository: AsyncMock) -> AccessLogService:
    return AccessLogService(repository)


def _entry(
    account: CurrentAccount = _HOSPITAL_USER, user_agent: str | None = "Chrome/1"
) -> AccessEntry:
    return AccessEntry(
        action=AccessAction.VIEW,
        account=account,
        checkup_result_id=10,
        ip_address="203.0.113.5",
        user_agent=user_agent,
    )


async def test_record_hospital_user_passes_user_type_center_and_request_id(
    service: AccessLogService, repository: AsyncMock
) -> None:
    entry = _entry()
    token = request_id_var.set("req-1")
    try:
        await service.record(entry)
    finally:
        request_id_var.reset(token)

    repository.create_access_log.assert_awaited_once_with(
        AccessLogCreateData(
            entry=entry, actor_type=AuditActorType.USER, center_id=7, request_id="req-1"
        )
    )


async def test_record_admin_passes_admin_type_without_center(
    service: AccessLogService, repository: AsyncMock
) -> None:
    # 관리자에게 center_id 가 있어도 비운다.
    admin = _ADMIN.model_copy(update={"center_id": 3})

    await service.record(_entry(account=admin))

    data: AccessLogCreateData = repository.create_access_log.await_args.args[0]
    assert (data.actor_type, data.center_id) == (AuditActorType.ADMIN, None)


async def test_record_long_user_agent_cuts_to_column_length(
    service: AccessLogService, repository: AsyncMock
) -> None:
    await service.record(_entry(user_agent="a" * 300))

    data: AccessLogCreateData = repository.create_access_log.await_args.args[0]
    assert data.entry.user_agent == "a" * 255


async def test_record_no_user_agent_keeps_none(
    service: AccessLogService, repository: AsyncMock
) -> None:
    await service.record(_entry(user_agent=None))

    data: AccessLogCreateData = repository.create_access_log.await_args.args[0]
    assert data.entry.user_agent is None


async def test_record_save_fails_raises_error(
    service: AccessLogService, repository: AsyncMock
) -> None:
    # 기록하지 못하면 요청도 실패해야 한다.
    repository.create_access_log.side_effect = RuntimeError("db down")

    with pytest.raises(RuntimeError):
        await service.record(_entry())
