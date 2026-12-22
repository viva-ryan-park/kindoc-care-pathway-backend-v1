"""CheckupResultSummaryService 단위 테스트 — repository·다른 service 를 mock 으로 바꾼다."""

from contextlib import nullcontext
from unittest.mock import AsyncMock

import pytest
from pytest_mock import MockerFixture

from app.auth.schemas import CurrentAccount
from app.checkup_centers.service import CheckupCenterService
from app.checkup_result_summaries.exceptions import (
    CheckupResultAccessDeniedError,
    CheckupResultNotFoundError,
    SummaryConfirmSentError,
    SummaryNotConfirmedError,
)
from app.checkup_result_summaries.repository import CheckupResultSummaryRepository
from app.checkup_result_summaries.schemas import (
    SummaryCancelData,
    SummaryConfirmData,
    SummaryConfirmRequest,
    SummaryStateResponse,
)
from app.checkup_result_summaries.service import CheckupResultSummaryService
from app.db.models import CheckupResultDispatch
from app.enums.accounts import AccountRole
from app.enums.checkup_results import SendState, SummaryState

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


@pytest.fixture(autouse=True)
def _no_transaction(mocker: MockerFixture) -> None:
    # 단위 테스트에는 DB 연결이 없다. 트랜잭션은 통합 테스트에서 본다.
    mocker.patch("app.checkup_result_summaries.service.in_transaction", return_value=nullcontext())


@pytest.fixture
def repository(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(CheckupResultSummaryRepository, instance=True)
    return mock


@pytest.fixture
def center_service(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(CheckupCenterService, instance=True)
    mock.find_accessible_center_ids.return_value = None
    return mock


@pytest.fixture
def service(repository: AsyncMock, center_service: AsyncMock) -> CheckupResultSummaryService:
    return CheckupResultSummaryService(repository, center_service)


def _dispatch(
    mocker: MockerFixture,
    *,
    center_id: int = 7,
    summary_state: SummaryState = SummaryState.AI_SUMMARY_SUCCESS,
    send_state: SendState | None = None,
) -> CheckupResultDispatch:
    dispatch: CheckupResultDispatch = mocker.Mock(
        spec=CheckupResultDispatch,
        id=20,
        summary_state=summary_state,
        send_state=send_state,
    )
    dispatch.checkup_result = mocker.Mock(center_id=center_id)
    return dispatch


def _request(summary: str = "위염 의심") -> SummaryConfirmRequest:
    return SummaryConfirmRequest.model_validate({"summary": summary})


@pytest.mark.parametrize("summary_state", list(SummaryState))
async def test_confirm_summary_any_summary_state_saves_and_returns_confirm(
    service: CheckupResultSummaryService,
    repository: AsyncMock,
    mocker: MockerFixture,
    summary_state: SummaryState,
) -> None:
    # 지금 종합소견 상태는 보지 않는다 (기존과 같음)
    repository.find_dispatch_for_update.return_value = _dispatch(
        mocker, summary_state=summary_state
    )

    result = await service.confirm_summary(10, _request(), _ADMIN)

    assert result == SummaryStateResponse(id=10, summary_state=SummaryState.SUMMARY_CONFIRM)
    repository.find_dispatch_for_update.assert_awaited_once_with(10)
    repository.confirm_summary.assert_awaited_once_with(
        SummaryConfirmData(dispatch_id=20, summary="위염 의심", account_id=_ADMIN.id)
    )


async def test_confirm_summary_missing_result_raises_not_found(
    service: CheckupResultSummaryService, repository: AsyncMock
) -> None:
    repository.find_dispatch_for_update.return_value = None

    with pytest.raises(CheckupResultNotFoundError):
        await service.confirm_summary(10, _request(), _ADMIN)

    repository.confirm_summary.assert_not_awaited()


async def test_confirm_summary_hospital_user_out_of_scope_raises_access_denied(
    service: CheckupResultSummaryService,
    repository: AsyncMock,
    center_service: AsyncMock,
    mocker: MockerFixture,
) -> None:
    repository.find_dispatch_for_update.return_value = _dispatch(mocker, center_id=8)
    center_service.find_accessible_center_ids.return_value = [7]

    with pytest.raises(CheckupResultAccessDeniedError):
        await service.confirm_summary(10, _request(), _HOSPITAL_USER)

    center_service.find_accessible_center_ids.assert_awaited_once_with(_HOSPITAL_USER)
    repository.confirm_summary.assert_not_awaited()


async def test_confirm_summary_hospital_user_in_scope_confirms(
    service: CheckupResultSummaryService,
    repository: AsyncMock,
    center_service: AsyncMock,
    mocker: MockerFixture,
) -> None:
    repository.find_dispatch_for_update.return_value = _dispatch(mocker, center_id=7)
    center_service.find_accessible_center_ids.return_value = [7]

    await service.confirm_summary(10, _request(), _HOSPITAL_USER)

    repository.confirm_summary.assert_awaited_once_with(
        SummaryConfirmData(dispatch_id=20, summary="위염 의심", account_id=_HOSPITAL_USER.id)
    )


@pytest.mark.parametrize("send_state", list(SendState))
async def test_confirm_summary_with_send_state_raises_sent(
    service: CheckupResultSummaryService,
    repository: AsyncMock,
    mocker: MockerFixture,
    send_state: SendState,
) -> None:
    repository.find_dispatch_for_update.return_value = _dispatch(mocker, send_state=send_state)

    with pytest.raises(SummaryConfirmSentError) as raised:
        await service.confirm_summary(10, _request(), _ADMIN)

    assert raised.value.details == [{"checkupResultId": 10}]
    repository.confirm_summary.assert_not_awaited()


@pytest.mark.parametrize(
    ("before", "expected"),
    [
        (SummaryState.AI_SUMMARY_SUCCESS, SummaryState.AI_SUMMARY_SUCCESS),
        (SummaryState.AI_SUMMARY_FAIL, SummaryState.AI_SUMMARY_FAIL),
        (None, SummaryState.REGISTERED),
    ],
)
async def test_cancel_summary_confirm_returns_state_before_confirm(
    service: CheckupResultSummaryService,
    repository: AsyncMock,
    mocker: MockerFixture,
    before: SummaryState | None,
    expected: SummaryState,
) -> None:
    repository.find_dispatch_for_update.return_value = _dispatch(
        mocker, summary_state=SummaryState.SUMMARY_CONFIRM
    )
    repository.find_state_before_confirm.return_value = before

    result = await service.cancel_summary_confirm(10, _ADMIN)

    assert result == SummaryStateResponse(id=10, summary_state=expected)
    repository.find_state_before_confirm.assert_awaited_once_with(20)
    repository.cancel_summary_confirm.assert_awaited_once_with(
        SummaryCancelData(
            dispatch_id=20, summary_state=expected, clears_send=False, account_id=_ADMIN.id
        )
    )


@pytest.mark.parametrize("send_state", list(SendState))
async def test_cancel_summary_confirm_with_send_state_clears_send(
    service: CheckupResultSummaryService,
    repository: AsyncMock,
    mocker: MockerFixture,
    send_state: SendState,
) -> None:
    # 발송 상태가 무엇이든 비운다. 정정 발송 길을 열어 둔다 (2026-12-18 결정)
    repository.find_dispatch_for_update.return_value = _dispatch(
        mocker, summary_state=SummaryState.SUMMARY_CONFIRM, send_state=send_state
    )
    repository.find_state_before_confirm.return_value = SummaryState.AI_SUMMARY_SUCCESS

    await service.cancel_summary_confirm(10, _HOSPITAL_USER)

    repository.cancel_summary_confirm.assert_awaited_once_with(
        SummaryCancelData(
            dispatch_id=20,
            summary_state=SummaryState.AI_SUMMARY_SUCCESS,
            clears_send=True,
            account_id=_HOSPITAL_USER.id,
        )
    )


@pytest.mark.parametrize(
    "summary_state", [state for state in SummaryState if state != SummaryState.SUMMARY_CONFIRM]
)
async def test_cancel_summary_confirm_not_confirmed_raises(
    service: CheckupResultSummaryService,
    repository: AsyncMock,
    mocker: MockerFixture,
    summary_state: SummaryState,
) -> None:
    repository.find_dispatch_for_update.return_value = _dispatch(
        mocker, summary_state=summary_state
    )

    with pytest.raises(SummaryNotConfirmedError) as raised:
        await service.cancel_summary_confirm(10, _ADMIN)

    assert raised.value.details == [{"checkupResultId": 10}]
    repository.cancel_summary_confirm.assert_not_awaited()


async def test_cancel_summary_confirm_missing_result_raises_not_found(
    service: CheckupResultSummaryService, repository: AsyncMock
) -> None:
    repository.find_dispatch_for_update.return_value = None

    with pytest.raises(CheckupResultNotFoundError):
        await service.cancel_summary_confirm(10, _ADMIN)


async def test_cancel_summary_confirm_out_of_scope_raises_access_denied(
    service: CheckupResultSummaryService,
    repository: AsyncMock,
    center_service: AsyncMock,
    mocker: MockerFixture,
) -> None:
    repository.find_dispatch_for_update.return_value = _dispatch(
        mocker, center_id=8, summary_state=SummaryState.SUMMARY_CONFIRM
    )
    center_service.find_accessible_center_ids.return_value = [7]

    with pytest.raises(CheckupResultAccessDeniedError):
        await service.cancel_summary_confirm(10, _HOSPITAL_USER)

    repository.cancel_summary_confirm.assert_not_awaited()
