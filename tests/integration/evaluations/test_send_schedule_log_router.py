"""유소견 발송 예약 이력 API 통합 테스트 — HTTP 요청부터 DB 까지."""

from datetime import UTC, date, datetime

from httpx import AsyncClient

from app.db.models import (
    AccessLog,
    Account,
    CheckupResultDispatch,
    CheckupResultEvaluationSendSchedule,
    SmallCheckup,
)
from app.enums.accounts import AccountRole
from app.enums.checkup_centers import CenterAccessScope
from app.enums.checkup_results import EvaluationSendStatus
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_center_group, create_checkup_center
from tests.factories.checkup_items import create_small_checkup
from tests.factories.checkup_results import create_checkup_result, create_checkup_result_dispatch
from tests.logins import post_login


def _url(checkup_result_id: int) -> str:
    return f"/api/v1/checkup-results/{checkup_result_id}/evaluation/send-schedule-logs"


def _at(hour: int) -> datetime:
    return datetime(2026, 12, 20, hour, tzinfo=UTC)


async def _headers(client: AsyncClient, account: Account) -> dict[str, str]:
    response = await post_login(client, json={"email": account.email, "password": PASSWORD})
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


async def _given_schedule(
    dispatch: CheckupResultDispatch,
    small_checkup: SmallCheckup,
    status: EvaluationSendStatus,
    *,
    created_hour: int,
    closed_hour: int | None = None,
    account: Account | None = None,
) -> None:
    schedule = await CheckupResultEvaluationSendSchedule.create(
        dispatch=dispatch,
        small_checkup=small_checkup,
        account=account,
        send_date=date(2026, 12, 24),
        status=status,
    )
    # 등록 시각은 created_at, 끝난 시각은 updated_at 이다
    await CheckupResultEvaluationSendSchedule.filter(id=schedule.id).update(
        created_at=_at(created_hour), updated_at=_at(closed_hour or created_hour)
    )


async def test_list_send_schedule_logs_expands_rows_into_events(client: AsyncClient) -> None:
    admin = await create_account(account_role=AccountRole.ADMIN)
    dispatch = await create_checkup_result_dispatch()
    hdl = await create_small_checkup(code="CH10", name="HDL 콜레스테롤")
    ldl = await create_small_checkup(code="CH11", name="LDL 콜레스테롤")
    # HDL: 1시 등록 → 3시 날짜 바꿈(옛 예약 취소) → 새 예약은 아직 예약 중
    await _given_schedule(
        dispatch, hdl, EvaluationSendStatus.CANCEL, created_hour=1, closed_hour=3, account=admin
    )
    await _given_schedule(
        dispatch, hdl, EvaluationSendStatus.RESERVED, created_hour=4, account=admin
    )
    # LDL: 2시 등록 → 5시 발송 실패, 그 뒤 시스템 대체 예약이 6시에 발송 성공
    await _given_schedule(
        dispatch, ldl, EvaluationSendStatus.FAIL, created_hour=2, closed_hour=5, account=admin
    )
    await _given_schedule(
        dispatch, ldl, EvaluationSendStatus.SUCCESS, created_hour=5, closed_hour=6
    )
    # 다른 결과의 예약은 넣지 않는다
    await _given_schedule(
        await create_checkup_result_dispatch(),
        hdl,
        EvaluationSendStatus.RESERVED,
        created_hour=7,
    )

    response = await client.get(
        _url(dispatch.checkup_result_id), headers=await _headers(client, admin)
    )

    assert response.status_code == 200
    registrant = {"id": admin.id, "name": admin.name}
    assert [
        (log["smallCheckupCode"], log["action"], log["occurredAt"], log["registrant"])
        for log in response.json()["data"]
    ] == [
        ("CH11", "SENT", "2026-12-20T15:00:00+09:00", None),
        ("CH11", "FAILED", "2026-12-20T14:00:00+09:00", None),
        # 시각이 같으면 먼저 펼친 사건이 앞이다
        ("CH11", "REGISTERED", "2026-12-20T14:00:00+09:00", None),
        ("CH10", "REGISTERED", "2026-12-20T13:00:00+09:00", registrant),
        ("CH10", "CANCELLED", "2026-12-20T12:00:00+09:00", None),
        ("CH11", "REGISTERED", "2026-12-20T11:00:00+09:00", registrant),
        ("CH10", "REGISTERED", "2026-12-20T10:00:00+09:00", registrant),
    ]
    first = response.json()["data"][0]
    assert (first["smallCheckupName"], first["sendDate"]) == ("LDL 콜레스테롤", "2026-12-24")
    assert await AccessLog.all().count() == 0


async def test_list_send_schedule_logs_shows_fail_retry(client: AsyncClient) -> None:
    admin = await create_account(account_role=AccountRole.ADMIN)
    dispatch = await create_checkup_result_dispatch()
    await _given_schedule(
        dispatch,
        await create_small_checkup(),
        EvaluationSendStatus.FAIL_RETRY,
        created_hour=1,
        closed_hour=2,
    )

    response = await client.get(
        _url(dispatch.checkup_result_id), headers=await _headers(client, admin)
    )

    assert [log["action"] for log in response.json()["data"]] == ["FAILED_RETRY", "REGISTERED"]


async def test_list_send_schedule_logs_without_rows_returns_empty(client: AsyncClient) -> None:
    dispatch = await create_checkup_result_dispatch()
    headers = await _headers(client, await create_account(account_role=AccountRole.ADMIN))

    response = await client.get(_url(dispatch.checkup_result_id), headers=headers)

    assert response.status_code == 200
    assert response.json()["data"] == []


async def test_list_send_schedule_logs_hides_registrant_outside_accessible_centers(
    client: AsyncClient,
) -> None:
    group = await create_center_group()
    own = await create_checkup_center(group=group, access_scope=CenterAccessScope.CENTER_GROUP)
    same_group = await create_checkup_center(group=group)
    viewer = await create_account(account_role=AccountRole.USER, center_id=own.id)
    colleague = await create_account(account_role=AccountRole.USER, center_id=same_group.id)
    admin = await create_account(account_role=AccountRole.ADMIN)
    dispatch = await create_checkup_result_dispatch(
        checkup_result=await create_checkup_result(center=own)
    )
    small_checkup = await create_small_checkup()
    await _given_schedule(
        dispatch,
        small_checkup,
        EvaluationSendStatus.CANCEL,
        created_hour=1,
        closed_hour=2,
        account=admin,
    )
    await _given_schedule(
        dispatch, small_checkup, EvaluationSendStatus.RESERVED, created_hour=3, account=colleague
    )

    response = await client.get(
        _url(dispatch.checkup_result_id), headers=await _headers(client, viewer)
    )

    assert [log["registrant"] for log in response.json()["data"]] == [
        {"id": colleague.id, "name": colleague.name},
        None,
        None,
    ]


async def test_list_send_schedule_logs_other_center_returns_403(client: AsyncClient) -> None:
    own = await create_checkup_center()
    account = await create_account(account_role=AccountRole.USER, center_id=own.id)
    dispatch = await create_checkup_result_dispatch()

    response = await client.get(
        _url(dispatch.checkup_result_id), headers=await _headers(client, account)
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "CENTER_ACCESS_DENIED"


async def test_list_send_schedule_logs_unknown_result_returns_404(client: AsyncClient) -> None:
    headers = await _headers(client, await create_account(account_role=AccountRole.ADMIN))

    response = await client.get(_url(999999), headers=headers)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "CHECKUP_RESULT_NOT_FOUND"


async def test_list_send_schedule_logs_no_token_returns_401(client: AsyncClient) -> None:
    response = await client.get(_url(1))

    assert response.status_code == 401
