"""CheckupResultService 단위 테스트 — repository·센터 service 를 mock 으로 바꿔 규칙만 본다."""

from contextlib import nullcontext
from datetime import UTC, date, datetime
from typing import Any
from unittest.mock import ANY, AsyncMock

import pytest
from pytest_mock import MockerFixture

from app.audit_logs.schemas import AuditEntry, account_actor
from app.audit_logs.service import AuditLogService
from app.auth.schemas import ClientInfo, CurrentAccount
from app.checkup_centers.exceptions import CenterNotOperatingError
from app.checkup_centers.service import CheckupCenterService
from app.checkup_results.exceptions import (
    CenterAccessDeniedError,
    CheckupCodeUnknownError,
    CheckupResultDuplicatedError,
    CheckupResultLockedError,
    CheckupResultNotAllowedError,
    CheckupResultValueEmptyError,
    CheckupResultValueInvalidError,
    ThirdPartyConsentRequiredError,
)
from app.checkup_results.repository import CheckupResultRepository
from app.checkup_results.schemas import (
    CheckupResultCreateData,
    CheckupResultCreateRequest,
    CheckupResultCreateResponse,
    CheckupResultDetailCreateData,
    CheckupResultDispatchCreateData,
    CheckupResultSaveResult,
    CheckupResultSummaryCreateData,
    CheckupResultValueData,
    WalkInCheckupResultData,
)
from app.checkup_results.service import CheckupResultService
from app.db.models import CheckupResult, CheckupResultDispatch, SmallCheckup, SmallCheckupCriteria
from app.enums.accounts import AccountRole
from app.enums.audit_logs import AuditAction, AuditTargetType
from app.enums.checkup_items import SmallCheckupValueType
from app.enums.checkup_results import CheckupType, SendState, SummaryKind, SummaryState

_ADMIN = CurrentAccount(
    id=1,
    user_key="0b8f5c1e-3f6a-4d2b-9c7e-1a2b3c4d5e6f",
    name="김관리",
    account_role=AccountRole.ADMIN,
    center_id=None,
    is_account_manager=False,
    is_password_change_required=False,
)
_HOSPITAL_USER = _ADMIN.model_copy(
    update={"id": 2, "name": "이담당", "account_role": AccountRole.USER, "center_id": 7}
)
_CLIENT = ClientInfo(ip_address="203.0.113.5", user_agent="Chrome/1")
# 2026-12-01 0시 KST
_CHECKUP_DATE = datetime(2026, 11, 30, 15, tzinfo=UTC)


@pytest.fixture
def repository(mocker: MockerFixture) -> AsyncMock:
    # autospec: 실제 repository 에 없는 메서드를 부르거나 인자를 틀리면 테스트가 실패한다.
    mock: AsyncMock = mocker.create_autospec(CheckupResultRepository, instance=True)
    mock.find_small_checkups_by_codes.return_value = []
    mock.find_active_criterias.return_value = []
    mock.find_duplicate_checkup_result_id.return_value = None
    return mock


@pytest.fixture
def audit_service(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(AuditLogService, instance=True)
    return mock


@pytest.fixture
def center_service(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(CheckupCenterService, instance=True)
    mock.get_center_id_by_code.return_value = 7
    mock.find_accessible_center_ids.return_value = None
    return mock


@pytest.fixture(autouse=True)
def _no_transaction(mocker: MockerFixture) -> None:
    # 단위 테스트에는 DB 연결이 없다. 트랜잭션은 통합 테스트에서 본다.
    mocker.patch("app.checkup_results.service.in_transaction", return_value=nullcontext())


@pytest.fixture
def service(
    repository: AsyncMock, audit_service: AsyncMock, center_service: AsyncMock
) -> CheckupResultService:
    return CheckupResultService(repository, audit_service, center_service)


def _request(**fields: Any) -> CheckupResultCreateRequest:
    values: dict[str, Any] = {
        "target_name": "홍길동",
        "target_gender": 1,
        "target_birthday": date(1980, 1, 2),
        "target_phone": "01012345678",
        "is_third_party": True,
        "center_code": "H00007",
        "checkup_type": CheckupType.TOTAL,
        "checkup_date": date(2026, 12, 1),
        "details": [{"small_checkup_code": "CH131", "value": "55"}],
    }
    values.update(fields)
    # 요청 스키마는 HTTP 로는 camelCase 만 받는다. 코드 안에서는 snake_case 이름으로 만든다.
    return CheckupResultCreateRequest.model_validate(values, by_name=True)


def _small_checkup(
    mocker: MockerFixture,
    *,
    id: int = 131,
    code: str = "CH131",
    unit: str = "mg/dL",
    is_result_use: bool = True,
    value_type: SmallCheckupValueType = SmallCheckupValueType.STRING,
) -> SmallCheckup:
    small_checkup: SmallCheckup = mocker.Mock(
        spec=SmallCheckup,
        id=id,
        code=code,
        unit=unit,
        is_result_use=is_result_use,
        value_type=value_type,
    )
    return small_checkup


def _criteria(
    mocker: MockerFixture,
    *,
    id: int = 900,
    small_checkup_id: int = 131,
    male: tuple[float | None, float | None] = (40, 60),
    female: tuple[float | None, float | None] = (50, 70),
    detail_graph_type: int = 1,
    is_positive: bool | None = None,
) -> SmallCheckupCriteria:
    criteria: SmallCheckupCriteria = mocker.Mock(
        spec=SmallCheckupCriteria,
        id=id,
        small_checkup_id=small_checkup_id,
        male_min=male[0],
        male_max=male[1],
        female_min=female[0],
        female_max=female[1],
        detail_graph_type=detail_graph_type,
        is_positive=is_positive,
    )
    return criteria


def _assert_edited_now(data: CheckupResultDispatchCreateData, started_at: datetime) -> None:
    """소견 수정 시각은 서비스가 부른 그 순간의 UTC 시각이다."""
    assert started_at <= data.summary_edited_at <= datetime.now(UTC)


def _given_saved(repository: AsyncMock, mocker: MockerFixture) -> None:
    repository.create_checkup_result.return_value = mocker.Mock(spec=CheckupResult, id=10)
    repository.create_walk_in_dispatch.return_value = mocker.Mock(
        spec=CheckupResultDispatch, id=20, summary_state=SummaryState.REGISTERED
    )


async def _saved_detail(
    service: CheckupResultService,
    repository: AsyncMock,
    mocker: MockerFixture,
    *,
    value: str,
    gender: int = 1,
    criteria: SmallCheckupCriteria | None = None,
) -> CheckupResultDetailCreateData:
    repository.find_small_checkups_by_codes.return_value = [_small_checkup(mocker)]
    repository.find_active_criterias.return_value = [] if criteria is None else [criteria]
    _given_saved(repository, mocker)

    await service.create_checkup_result(
        _request(target_gender=gender, details=[{"small_checkup_code": "CH131", "value": value}]),
        _ADMIN,
        _CLIENT,
    )

    details: list[CheckupResultDetailCreateData] = (
        repository.create_checkup_result_details.await_args.args[1]
    )
    return details[0]


async def test_create_checkup_result_saves_result_details_dispatch_and_audit(
    service: CheckupResultService,
    repository: AsyncMock,
    audit_service: AsyncMock,
    center_service: AsyncMock,
    mocker: MockerFixture,
) -> None:
    repository.find_small_checkups_by_codes.return_value = [_small_checkup(mocker)]
    repository.find_active_criterias.return_value = [_criteria(mocker)]
    _given_saved(repository, mocker)
    started_at = datetime.now(UTC)

    response = await service.create_checkup_result(_request(), _HOSPITAL_USER, _CLIENT)

    assert response == CheckupResultCreateResponse(id=10, summary_state=SummaryState.REGISTERED)
    center_service.get_center_id_by_code.assert_awaited_once_with("H00007")
    center_service.ensure_center_operating.assert_awaited_once_with(7)
    repository.find_small_checkups_by_codes.assert_awaited_once_with(["CH131"])
    repository.find_active_criterias.assert_awaited_once_with([131])
    repository.find_duplicate_checkup_result_id.assert_awaited_once_with(
        target_name="홍길동",
        target_gender=1,
        target_birthday=date(1980, 1, 2),
        target_phone="01012345678",
        center_id=7,
        checkup_date=_CHECKUP_DATE,
    )
    repository.create_checkup_result.assert_awaited_once_with(
        CheckupResultCreateData(
            target_name="홍길동",
            target_gender=1,
            target_birthday=date(1980, 1, 2),
            center_id=7,
            checkup_type=CheckupType.TOTAL,
            checkup_date=_CHECKUP_DATE,
        )
    )
    repository.create_checkup_result_details.assert_awaited_once_with(
        10,
        [
            CheckupResultDetailCreateData(
                small_checkup_id=131,
                small_checkup_criteria_id=900,
                value="55",
                unit="mg/dL",
                is_positive=None,
                is_warning=False,
            )
        ],
    )
    _assert_edited_now(repository.create_walk_in_dispatch.await_args.args[1], started_at)
    repository.create_walk_in_dispatch.assert_awaited_once_with(
        10,
        CheckupResultDispatchCreateData(
            account_id=2,
            target_phone="01012345678",
            is_third_party=True,
            summary_edited_at=ANY,
        ),
    )
    repository.create_checkup_result_summary.assert_not_awaited()
    audit_service.record.assert_awaited_once_with(
        AuditEntry(
            action=AuditAction.CHECKUP_RESULT_CREATED,
            actor=account_actor(_HOSPITAL_USER),
            target_type=AuditTargetType.CHECKUP_RESULT,
            target_id="10",
            after_value={
                "center_id": 7,
                "checkup_type": CheckupType.TOTAL,
                "checkup_date": "2026-12-01",
                "detail_count": 1,
                "source": "SINGLE",
            },
            ip_address="203.0.113.5",
            user_agent="Chrome/1",
        )
    )


async def test_create_checkup_result_summary_code_saves_hospital_summary(
    service: CheckupResultService,
    repository: AsyncMock,
    audit_service: AsyncMock,
    mocker: MockerFixture,
) -> None:
    repository.find_small_checkups_by_codes.return_value = [_small_checkup(mocker)]
    _given_saved(repository, mocker)
    request = _request(
        details=[
            {"small_checkup_code": "CH131", "value": "55"},
            {"small_checkup_code": "CH673", "value": "이상 소견 없음"},
        ]
    )

    await service.create_checkup_result(request, _ADMIN, _CLIENT)

    repository.find_small_checkups_by_codes.assert_awaited_once_with(["CH131"])
    details = repository.create_checkup_result_details.await_args.args[1]
    assert [detail.small_checkup_id for detail in details] == [131]
    repository.create_checkup_result_summary.assert_awaited_once_with(
        20,
        CheckupResultSummaryCreateData(summary="이상 소견 없음", status=SummaryKind.HUMAN_PRIMARY),
    )
    entry: AuditEntry = audit_service.record.await_args.args[0]
    assert entry.after_value is not None
    assert entry.after_value["detail_count"] == 1


async def test_create_checkup_result_without_consent_raises_consent_required(
    service: CheckupResultService, repository: AsyncMock, center_service: AsyncMock
) -> None:
    with pytest.raises(ThirdPartyConsentRequiredError):
        await service.create_checkup_result(_request(is_third_party=False), _ADMIN, _CLIENT)

    center_service.get_center_id_by_code.assert_not_awaited()
    repository.create_checkup_result.assert_not_awaited()


async def test_create_checkup_result_empty_values_raises_value_empty_with_codes(
    service: CheckupResultService, repository: AsyncMock
) -> None:
    request = _request(
        details=[
            {"small_checkup_code": "CH131", "value": ""},
            {"small_checkup_code": "CH132", "value": "10"},
            {"small_checkup_code": "CH673", "value": ""},
        ]
    )

    with pytest.raises(CheckupResultValueEmptyError) as error:
        await service.create_checkup_result(request, _ADMIN, _CLIENT)

    assert error.value.details == [{"smallCheckupCodes": ["CH131", "CH673"]}]
    repository.create_checkup_result.assert_not_awaited()


async def test_create_checkup_result_not_operating_center_raises_not_operating(
    service: CheckupResultService, repository: AsyncMock, center_service: AsyncMock
) -> None:
    center_service.ensure_center_operating.side_effect = CenterNotOperatingError()

    with pytest.raises(CenterNotOperatingError):
        await service.create_checkup_result(_request(), _ADMIN, _CLIENT)

    repository.create_checkup_result.assert_not_awaited()


async def test_create_checkup_result_center_outside_scope_raises_access_denied(
    service: CheckupResultService, repository: AsyncMock, center_service: AsyncMock
) -> None:
    center_service.find_accessible_center_ids.return_value = [8, 9]

    with pytest.raises(CenterAccessDeniedError):
        await service.create_checkup_result(_request(), _HOSPITAL_USER, _CLIENT)

    center_service.find_accessible_center_ids.assert_awaited_once_with(_HOSPITAL_USER)
    repository.create_checkup_result.assert_not_awaited()


async def test_create_checkup_result_center_in_scope_saves(
    service: CheckupResultService,
    repository: AsyncMock,
    center_service: AsyncMock,
    mocker: MockerFixture,
) -> None:
    center_service.find_accessible_center_ids.return_value = [7, 8]
    repository.find_small_checkups_by_codes.return_value = [_small_checkup(mocker)]
    _given_saved(repository, mocker)

    await service.create_checkup_result(_request(), _HOSPITAL_USER, _CLIENT)

    repository.create_checkup_result.assert_awaited_once()


async def test_create_checkup_result_unknown_codes_raises_code_unknown_with_codes(
    service: CheckupResultService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    repository.find_small_checkups_by_codes.return_value = [_small_checkup(mocker)]
    request = _request(
        details=[
            {"small_checkup_code": "CH131", "value": "55"},
            {"small_checkup_code": "CH99998", "value": "1"},
            {"small_checkup_code": "CH99999", "value": "2"},
        ]
    )

    with pytest.raises(CheckupCodeUnknownError) as error:
        await service.create_checkup_result(request, _ADMIN, _CLIENT)

    assert error.value.details == [{"smallCheckupCodes": ["CH99998", "CH99999"]}]
    repository.create_checkup_result.assert_not_awaited()


async def test_create_checkup_result_not_result_use_raises_not_allowed(
    service: CheckupResultService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    repository.find_small_checkups_by_codes.return_value = [
        _small_checkup(mocker, is_result_use=False)
    ]

    with pytest.raises(CheckupResultNotAllowedError) as error:
        await service.create_checkup_result(_request(), _ADMIN, _CLIENT)

    assert error.value.details == [{"smallCheckupCodes": ["CH131"]}]
    repository.create_checkup_result.assert_not_awaited()


@pytest.mark.parametrize(
    ("value_type", "value"),
    [
        (SmallCheckupValueType.INT, "1.5"),
        (SmallCheckupValueType.INT, "01"),
        (SmallCheckupValueType.UINT, "-1"),
        (SmallCheckupValueType.DECIMAL, "1.23456"),
        (SmallCheckupValueType.DECIMAL, "abc"),
        (SmallCheckupValueType.UDECIMAL, "-0.5"),
    ],
)
async def test_create_checkup_result_wrong_format_raises_value_invalid(
    service: CheckupResultService,
    repository: AsyncMock,
    mocker: MockerFixture,
    value_type: SmallCheckupValueType,
    value: str,
) -> None:
    repository.find_small_checkups_by_codes.return_value = [
        _small_checkup(mocker, value_type=value_type)
    ]
    request = _request(details=[{"small_checkup_code": "CH131", "value": value}])

    with pytest.raises(CheckupResultValueInvalidError) as error:
        await service.create_checkup_result(request, _ADMIN, _CLIENT)

    assert error.value.details == [{"smallCheckupCode": "CH131", "valueType": value_type}]
    repository.create_checkup_result.assert_not_awaited()


@pytest.mark.parametrize(
    ("value_type", "value"),
    [
        (SmallCheckupValueType.INT, "-12"),
        (SmallCheckupValueType.UINT, "0"),
        (SmallCheckupValueType.DECIMAL, "-1.2345"),
        (SmallCheckupValueType.UDECIMAL, "10.5"),
        (SmallCheckupValueType.STRING, "음성"),
    ],
)
async def test_create_checkup_result_right_format_saves(
    service: CheckupResultService,
    repository: AsyncMock,
    mocker: MockerFixture,
    value_type: SmallCheckupValueType,
    value: str,
) -> None:
    repository.find_small_checkups_by_codes.return_value = [
        _small_checkup(mocker, value_type=value_type)
    ]
    _given_saved(repository, mocker)
    request = _request(details=[{"small_checkup_code": "CH131", "value": value}])

    await service.create_checkup_result(request, _ADMIN, _CLIENT)

    repository.create_checkup_result.assert_awaited_once()


async def test_create_checkup_result_text_value_for_range_criteria_raises_value_invalid(
    service: CheckupResultService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    repository.find_small_checkups_by_codes.return_value = [_small_checkup(mocker)]
    repository.find_active_criterias.return_value = [_criteria(mocker, detail_graph_type=3)]
    request = _request(details=[{"small_checkup_code": "CH131", "value": "정상"}])

    with pytest.raises(CheckupResultValueInvalidError) as error:
        await service.create_checkup_result(request, _ADMIN, _CLIENT)

    assert error.value.details == [
        {"smallCheckupCode": "CH131", "valueType": SmallCheckupValueType.STRING}
    ]
    repository.create_checkup_result.assert_not_awaited()


async def test_create_checkup_result_duplicate_raises_duplicated_with_id(
    service: CheckupResultService,
    repository: AsyncMock,
    audit_service: AsyncMock,
    mocker: MockerFixture,
) -> None:
    repository.find_small_checkups_by_codes.return_value = [_small_checkup(mocker)]
    repository.find_duplicate_checkup_result_id.return_value = 5

    with pytest.raises(CheckupResultDuplicatedError) as error:
        await service.create_checkup_result(_request(), _ADMIN, _CLIENT)

    assert error.value.details == [{"checkupResultId": 5}]
    repository.create_checkup_result.assert_not_awaited()
    audit_service.record.assert_not_awaited()


async def test_create_checkup_result_without_criteria_saves_without_warning(
    service: CheckupResultService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    detail = await _saved_detail(service, repository, mocker, value="양성")

    assert detail.small_checkup_criteria_id is None
    assert detail.is_positive is None
    assert detail.is_warning is False


@pytest.mark.parametrize(
    ("gender", "value", "is_warning"),
    [
        (1, "40", False),
        (1, "60", False),
        (1, "39.9", True),
        (1, "60.1", True),
        (2, "45", True),
        (2, "65", False),
    ],
)
async def test_create_checkup_result_range_warning_uses_gender_range(
    service: CheckupResultService,
    repository: AsyncMock,
    mocker: MockerFixture,
    gender: int,
    value: str,
    is_warning: bool,
) -> None:
    detail = await _saved_detail(
        service, repository, mocker, value=value, gender=gender, criteria=_criteria(mocker)
    )

    assert detail.is_warning is is_warning


@pytest.mark.parametrize(
    ("male", "value", "is_warning"),
    [
        # 기존과 같이 0 은 "기준 없음"이다 (2026-12-17 결정).
        ((0, 25), "-10", False),
        ((0, 25), "26", True),
        ((40, None), "39", True),
        ((40, None), "1000", False),
        ((None, 89), "90", True),
        ((None, 89), "-5", False),
        ((None, None), "1000", False),
    ],
)
async def test_create_checkup_result_range_warning_treats_zero_and_empty_as_no_bound(
    service: CheckupResultService,
    repository: AsyncMock,
    mocker: MockerFixture,
    male: tuple[float | None, float | None],
    value: str,
    is_warning: bool,
) -> None:
    detail = await _saved_detail(
        service, repository, mocker, value=value, criteria=_criteria(mocker, male=male)
    )

    assert detail.is_warning is is_warning


@pytest.mark.parametrize(
    ("is_positive", "value", "is_warning"),
    [
        (False, "양성", True),
        (False, "음성", False),
        (True, "음성", True),
        (True, "양성", False),
        (None, "양성", False),
    ],
)
async def test_create_checkup_result_text_criteria_warning_uses_positive(
    service: CheckupResultService,
    repository: AsyncMock,
    mocker: MockerFixture,
    is_positive: bool | None,
    value: str,
    is_warning: bool,
) -> None:
    criteria = _criteria(mocker, detail_graph_type=5, is_positive=is_positive)

    detail = await _saved_detail(service, repository, mocker, value=value, criteria=criteria)

    assert detail.is_warning is is_warning
    assert detail.is_positive is is_positive


def _bulk_data(**fields: Any) -> WalkInCheckupResultData:
    values: dict[str, Any] = {
        "target_name": "홍길동",
        "target_gender": 1,
        "target_birthday": date(1980, 1, 2),
        "target_phone": "01012345678",
        "is_third_party": True,
        "center_code": "H00007",
        "checkup_type": CheckupType.RECRUIT,
        "checkup_date": date(2026, 12, 1),
        "values": (
            CheckupResultValueData(small_checkup_code="CH131", value="55"),
            CheckupResultValueData(small_checkup_code="CH673", value="이상 소견 없음"),
        ),
    }
    values.update(fields)
    return WalkInCheckupResultData(**values)


def _given_existing(
    repository: AsyncMock,
    mocker: MockerFixture,
    *,
    summary_state: SummaryState = SummaryState.AI_SUMMARY_SUCCESS,
    send_state: SendState | None = None,
) -> None:
    repository.find_duplicate_checkup_result_id.return_value = 10
    repository.get_dispatch_for_update.return_value = mocker.Mock(
        spec=CheckupResultDispatch, id=20, summary_state=summary_state, send_state=send_state
    )


def _bulk_audit(action: AuditAction) -> AuditEntry:
    return AuditEntry(
        action=action,
        actor=account_actor(_HOSPITAL_USER),
        target_type=AuditTargetType.CHECKUP_RESULT,
        target_id="10",
        after_value={
            "center_id": 7,
            "checkup_type": CheckupType.RECRUIT,
            "checkup_date": "2026-12-01",
            "detail_count": 1,
            "source": "BULK",
        },
        ip_address="203.0.113.5",
        user_agent="Chrome/1",
    )


async def test_save_bulk_checkup_result_new_creates_and_records_bulk_source(
    service: CheckupResultService,
    repository: AsyncMock,
    audit_service: AsyncMock,
    mocker: MockerFixture,
) -> None:
    repository.find_small_checkups_by_codes.return_value = [_small_checkup(mocker)]
    _given_saved(repository, mocker)

    result = await service.save_bulk_checkup_result(_bulk_data(), _HOSPITAL_USER, _CLIENT)

    assert result == CheckupResultSaveResult(id=10, is_created=True)
    repository.create_checkup_result.assert_awaited_once_with(
        CheckupResultCreateData(
            target_name="홍길동",
            target_gender=1,
            target_birthday=date(1980, 1, 2),
            center_id=7,
            checkup_type=CheckupType.RECRUIT,
            checkup_date=_CHECKUP_DATE,
        )
    )
    repository.create_checkup_result_summary.assert_awaited_once_with(
        20,
        CheckupResultSummaryCreateData(summary="이상 소견 없음", status=SummaryKind.HUMAN_PRIMARY),
    )
    repository.get_dispatch_for_update.assert_not_awaited()
    audit_service.record.assert_awaited_once_with(_bulk_audit(AuditAction.CHECKUP_RESULT_CREATED))


async def test_save_bulk_checkup_result_existing_overwrites_and_resets_state(
    service: CheckupResultService,
    repository: AsyncMock,
    audit_service: AsyncMock,
    mocker: MockerFixture,
) -> None:
    repository.find_small_checkups_by_codes.return_value = [_small_checkup(mocker)]
    _given_existing(repository, mocker)
    started_at = datetime.now(UTC)

    result = await service.save_bulk_checkup_result(_bulk_data(), _HOSPITAL_USER, _CLIENT)

    assert result == CheckupResultSaveResult(id=10, is_created=False)
    repository.find_duplicate_checkup_result_id.assert_awaited_once_with(
        target_name="홍길동",
        target_gender=1,
        target_birthday=date(1980, 1, 2),
        target_phone="01012345678",
        center_id=7,
        checkup_date=_CHECKUP_DATE,
    )
    repository.create_checkup_result.assert_not_awaited()
    repository.create_walk_in_dispatch.assert_not_awaited()
    repository.get_dispatch_for_update.assert_awaited_once_with(10)
    repository.update_checkup_type.assert_awaited_once_with(10, CheckupType.RECRUIT)
    repository.delete_checkup_result_details.assert_awaited_once_with(10)
    repository.create_checkup_result_details.assert_awaited_once_with(
        10,
        [
            CheckupResultDetailCreateData(
                small_checkup_id=131,
                small_checkup_criteria_id=None,
                value="55",
                unit="mg/dL",
                is_positive=None,
                is_warning=False,
            )
        ],
    )
    _assert_edited_now(repository.reset_walk_in_dispatch.await_args.args[1], started_at)
    repository.reset_walk_in_dispatch.assert_awaited_once_with(
        20,
        CheckupResultDispatchCreateData(
            account_id=2,
            target_phone="01012345678",
            is_third_party=True,
            summary_edited_at=ANY,
        ),
    )
    repository.create_checkup_result_summary.assert_awaited_once_with(
        20,
        CheckupResultSummaryCreateData(summary="이상 소견 없음", status=SummaryKind.HUMAN_PRIMARY),
    )
    audit_service.record.assert_awaited_once_with(_bulk_audit(AuditAction.CHECKUP_RESULT_UPDATED))


@pytest.mark.parametrize(
    ("summary_state", "send_state"),
    [
        (SummaryState.SUMMARY_CONFIRM, None),
        (SummaryState.AI_SUMMARY_SUCCESS, SendState.WAIT),
        (SummaryState.REGISTERED, SendState.CANCEL),
    ],
)
async def test_save_bulk_checkup_result_confirmed_or_sent_raises_locked(
    service: CheckupResultService,
    repository: AsyncMock,
    audit_service: AsyncMock,
    mocker: MockerFixture,
    summary_state: SummaryState,
    send_state: SendState | None,
) -> None:
    repository.find_small_checkups_by_codes.return_value = [_small_checkup(mocker)]
    _given_existing(repository, mocker, summary_state=summary_state, send_state=send_state)

    with pytest.raises(CheckupResultLockedError) as raised:
        await service.save_bulk_checkup_result(_bulk_data(), _HOSPITAL_USER, _CLIENT)

    assert raised.value.details == [{"checkupResultId": 10}]
    repository.delete_checkup_result_details.assert_not_awaited()
    repository.reset_walk_in_dispatch.assert_not_awaited()
    audit_service.record.assert_not_awaited()


async def test_save_bulk_checkup_result_runs_same_checks_as_single(
    service: CheckupResultService, repository: AsyncMock
) -> None:
    with pytest.raises(ThirdPartyConsentRequiredError):
        await service.save_bulk_checkup_result(
            _bulk_data(is_third_party=False), _HOSPITAL_USER, _CLIENT
        )

    repository.find_duplicate_checkup_result_id.assert_not_awaited()
