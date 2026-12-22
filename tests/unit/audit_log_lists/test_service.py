"""AuditLogListService 단위 테스트 — 의존하는 것은 mock 으로 바꿔 규칙만 본다."""

from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from unittest.mock import AsyncMock

import pytest
from pytest_mock import MockerFixture

from app.access_logs.schemas import AccessEntry
from app.access_logs.service import AccessLogService
from app.audit_log_lists.repository import AuditLogListRepository
from app.audit_log_lists.schemas import (
    AccessLogListFilter,
    AccessLogListQuery,
    AuditLogListFilter,
    AuditLogListQuery,
)
from app.audit_log_lists.service import AuditLogListService
from app.auth.schemas import ClientInfo, CurrentAccount
from app.checkup_centers.service import CheckupCenterService
from app.db.models import AccessLog, AuditLog
from app.enums.access_logs import AccessAction, AccessReason
from app.enums.accounts import AccountRole
from app.enums.audit_logs import AuditAction, AuditActorType, AuditTargetType
from app.lib.timezones import KST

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
_CLIENT = ClientInfo(ip_address="203.0.113.5", user_agent="Chrome/1")


@pytest.fixture
def repository(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(AuditLogListRepository, instance=True)
    return mock


@pytest.fixture
def center_service(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(CheckupCenterService, instance=True)
    mock.find_center_names.return_value = {}
    return mock


@pytest.fixture
def access_log_service(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(AccessLogService, instance=True)
    return mock


@pytest.fixture
def service(
    repository: AsyncMock, center_service: AsyncMock, access_log_service: AsyncMock
) -> AuditLogListService:
    return AuditLogListService(repository, center_service, access_log_service)


def _query(**fields: Any) -> AuditLogListQuery:
    return AuditLogListQuery.model_validate(fields, by_name=True)


def _log(mocker: MockerFixture, *, id: int, center_id: int | None) -> AuditLog:
    log: AuditLog = mocker.Mock(
        spec=AuditLog,
        id=id,
        created_at=datetime(2026, 12, 21, 1, tzinfo=UTC),
        actor_account_id=3,
        actor_name="이담당",
        actor_type=AuditActorType.USER,
        center_id=center_id,
        action=AuditAction.ACCOUNT_UPDATED,
        target_type=AuditTargetType.ACCOUNT,
        target_id="5",
        before_value={"name": "가"},
        after_value={"name": "나"},
        reason="이름 정정",
        login_email=None,
        ip_address="203.0.113.7",
        user_agent="Chrome/1",
        request_id="req-1",
    )
    return log


def _given_page(repository: AsyncMock, mocker: MockerFixture, *logs: AuditLog) -> None:
    repository.find_audit_logs_paged.return_value = mocker.Mock(
        items=list(logs), page=1, pages=1, size=20, total=len(logs)
    )


async def test_list_audit_logs_builds_filter_from_query(
    service: AuditLogListService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    _given_page(repository, mocker)
    query = _query(
        start_date=date(2026, 12, 1),
        end_date=date(2026, 12, 3),
        center_id=7,
        account_id=3,
        action=AuditAction.ACCOUNT_UPDATED,
        target_type=AuditTargetType.ACCOUNT,
        target_id="5",
    )

    await service.list_audit_logs(query, _ADMIN, _CLIENT)

    repository.find_audit_logs_paged.assert_awaited_once_with(
        AuditLogListFilter(
            start_at=datetime(2026, 11, 30, 15, tzinfo=UTC),
            end_at=datetime(2026, 12, 3, 15, tzinfo=UTC),
            center_id=7,
            account_id=3,
            action=AuditAction.ACCOUNT_UPDATED,
            target_type=AuditTargetType.ACCOUNT,
            target_id="5",
        ),
        query,
    )


async def test_list_audit_logs_without_period_uses_last_90_days(
    service: AuditLogListService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    _given_page(repository, mocker)

    await service.list_audit_logs(_query(), _ADMIN, _CLIENT)

    today = datetime.now(KST).date()
    list_filter = repository.find_audit_logs_paged.call_args.args[0]
    assert list_filter.start_at == datetime.combine(
        today - timedelta(days=90), time.min, KST
    ).astimezone(UTC)
    assert list_filter.end_at == datetime.combine(
        today + timedelta(days=1), time.min, KST
    ).astimezone(UTC)


async def test_list_audit_logs_records_log_view_with_used_period(
    service: AuditLogListService,
    repository: AsyncMock,
    access_log_service: AsyncMock,
    mocker: MockerFixture,
) -> None:
    _given_page(repository, mocker)

    await service.list_audit_logs(_query(end_date=date(2026, 12, 31), page=2), _ADMIN, _CLIENT)

    access_log_service.record.assert_awaited_once_with(
        AccessEntry(
            action=AccessAction.LOG_VIEW,
            account=_ADMIN,
            detail={
                "log": "AUDIT",
                "page": 2,
                "size": 20,
                "startDate": "2026-10-02",
                "endDate": "2026-12-31",
                "centerId": None,
                "accountId": None,
                "action": None,
                "targetType": None,
                "targetId": None,
            },
            ip_address="203.0.113.5",
            user_agent="Chrome/1",
        )
    )


async def test_list_audit_logs_maps_all_fields_and_center_name(
    service: AuditLogListService,
    repository: AsyncMock,
    center_service: AsyncMock,
    mocker: MockerFixture,
) -> None:
    _given_page(
        repository,
        mocker,
        _log(mocker, id=3, center_id=8),
        _log(mocker, id=2, center_id=7),
        _log(mocker, id=1, center_id=None),
    )
    # 8번 센터는 지워져 이름이 없다
    center_service.find_center_names.return_value = {7: "강남센터"}

    response = await service.list_audit_logs(_query(), _ADMIN, _CLIENT)

    center_service.find_center_names.assert_awaited_once_with([7, 8])
    assert [(item.id, item.center_name) for item in response.items] == [
        (3, None),
        (2, "강남센터"),
        (1, None),
    ]
    assert response.items[1].model_dump(mode="json", by_alias=True) == {
        "id": 2,
        "createdAt": "2026-12-21T10:00:00+09:00",
        "accountId": 3,
        "actorName": "이담당",
        "actorType": "USER",
        "centerId": 7,
        "centerName": "강남센터",
        "action": "ACCOUNT_UPDATED",
        "targetType": "ACCOUNT",
        "targetId": "5",
        "beforeValue": {"name": "가"},
        "afterValue": {"name": "나"},
        "reason": "이름 정정",
        "loginEmail": None,
        "ipAddress": "203.0.113.7",
        "userAgent": "Chrome/1",
        "requestId": "req-1",
    }
    assert response.page_data.total == 3


def _access_log(mocker: MockerFixture, *, id: int, center_id: int | None) -> AccessLog:
    log: AccessLog = mocker.Mock(
        spec=AccessLog,
        id=id,
        created_at=datetime(2026, 12, 21, 2, tzinfo=UTC),
        account_id=3,
        account=mocker.Mock(spec=["name"]),
        actor_type=AuditActorType.USER,
        center_id=center_id,
        action=AccessAction.VIEW,
        checkup_result_id=9001,
        detail=None,
        reason_code=AccessReason.ETC,
        reason_detail="보험 청구 확인",
        ip_address="203.0.113.7",
        user_agent="Chrome/1",
        request_id="req-2",
    )
    log.account.name = "이담당"
    return log


async def test_list_access_logs_builds_filter_and_records_log_view(
    service: AuditLogListService,
    repository: AsyncMock,
    access_log_service: AsyncMock,
    mocker: MockerFixture,
) -> None:
    repository.find_access_logs_paged.return_value = mocker.Mock(
        items=[], page=1, pages=0, size=20, total=0
    )
    query = AccessLogListQuery.model_validate(
        {
            "start_date": date(2026, 12, 1),
            "end_date": date(2026, 12, 3),
            "center_id": 7,
            "account_id": 3,
            "action": AccessAction.VIEW,
            "checkup_result_id": 9001,
        },
        by_name=True,
    )

    await service.list_access_logs(query, _ADMIN, _CLIENT)

    repository.find_access_logs_paged.assert_awaited_once_with(
        AccessLogListFilter(
            start_at=datetime(2026, 11, 30, 15, tzinfo=UTC),
            end_at=datetime(2026, 12, 3, 15, tzinfo=UTC),
            center_id=7,
            account_id=3,
            action=AccessAction.VIEW,
            checkup_result_id=9001,
        ),
        query,
    )
    access_log_service.record.assert_awaited_once_with(
        AccessEntry(
            action=AccessAction.LOG_VIEW,
            account=_ADMIN,
            detail={
                "log": "ACCESS",
                "page": 1,
                "size": 20,
                "startDate": "2026-12-01",
                "endDate": "2026-12-03",
                "centerId": 7,
                "accountId": 3,
                "action": "VIEW",
                "checkupResultId": 9001,
            },
            ip_address="203.0.113.5",
            user_agent="Chrome/1",
        )
    )


async def test_list_access_logs_maps_all_fields_and_names(
    service: AuditLogListService,
    repository: AsyncMock,
    center_service: AsyncMock,
    mocker: MockerFixture,
) -> None:
    repository.find_access_logs_paged.return_value = mocker.Mock(
        items=[_access_log(mocker, id=2, center_id=7), _access_log(mocker, id=1, center_id=None)],
        page=1,
        pages=1,
        size=20,
        total=2,
    )
    center_service.find_center_names.return_value = {7: "강남센터"}

    response = await service.list_access_logs(AccessLogListQuery(), _ADMIN, _CLIENT)

    center_service.find_center_names.assert_awaited_once_with([7])
    assert response.items[1].center_name is None
    assert response.items[0].model_dump(mode="json", by_alias=True) == {
        "id": 2,
        "createdAt": "2026-12-21T11:00:00+09:00",
        "accountId": 3,
        "accountName": "이담당",
        "actorType": "USER",
        "centerId": 7,
        "centerName": "강남센터",
        "action": "VIEW",
        "checkupResultId": 9001,
        "detail": None,
        "reasonCode": "ETC",
        "reasonDetail": "보험 청구 확인",
        "ipAddress": "203.0.113.7",
        "userAgent": "Chrome/1",
        "requestId": "req-2",
    }
