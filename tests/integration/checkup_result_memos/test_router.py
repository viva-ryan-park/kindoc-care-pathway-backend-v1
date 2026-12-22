"""검진 결과 메모 API 통합 테스트 — HTTP 요청부터 DB 까지."""

from typing import Any

from httpx import AsyncClient
from pytest_mock import MockerFixture

from app.audit_logs.service import AuditLogService
from app.db.models import AccessLog, Account, AuditLog, CheckupResultDispatch, CheckupResultMemo
from app.enums.accounts import AccountRole
from app.enums.audit_logs import AuditAction, AuditTargetType
from app.enums.checkup_results import MemoWriterType
from app.lib.timezones import to_kst
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_checkup_center
from tests.factories.checkup_results import (
    create_checkup_result,
    create_checkup_result_dispatch,
    create_checkup_result_memo,
)
from tests.logins import post_login


def _url(dispatch: CheckupResultDispatch, memo_id: int | None = None) -> str:
    url = f"/api/v1/checkup-results/{dispatch.checkup_result_id}/memos"
    return url if memo_id is None else f"{url}/{memo_id}"


async def _headers(client: AsyncClient, account: Account) -> dict[str, str]:
    response = await post_login(client, json={"email": account.email, "password": PASSWORD})
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


async def _hospital_dispatch() -> tuple[Account, CheckupResultDispatch]:
    center = await create_checkup_center()
    user = await create_account(account_role=AccountRole.USER, center_id=center.id)
    dispatch = await create_checkup_result_dispatch(
        checkup_result=await create_checkup_result(center=center)
    )
    return user, dispatch


def _ids(data: dict[str, Any]) -> list[int]:
    return [item["id"] for item in data["items"]]


async def test_list_memos_returns_writer_memos_newest_first(client: AsyncClient) -> None:
    admin = await create_account(account_role=AccountRole.ADMIN)
    dispatch = await create_checkup_result_dispatch()
    older = await create_checkup_result_memo(dispatch=dispatch, account=admin, memo="첫 메모")
    newer = await create_checkup_result_memo(dispatch=dispatch, account=admin, memo="둘째 메모")
    await create_checkup_result_memo(dispatch=dispatch, writer_type=MemoWriterType.HOSPITAL)
    await create_checkup_result_memo(account=admin)

    response = await client.get(
        _url(dispatch), headers=await _headers(client, admin), params={"writer": "ADMIN"}
    )

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert _ids(data) == [newer.id, older.id]
    assert data["items"][0] == {
        "id": newer.id,
        "memo": "둘째 메모",
        "createdAt": to_kst(newer.created_at).isoformat(timespec="seconds"),
        "updatedAt": to_kst(newer.updated_at).isoformat(timespec="seconds"),
        "author": {"id": admin.id, "name": admin.name, "email": admin.email, "role": "ADMIN"},
    }
    assert data["pageData"] == {"page": 1, "pages": 1, "size": 10, "total": 2}
    # 담당자끼리 남기는 글이라 열람 기록을 남기지 않는다
    assert await AccessLog.all().count() == 0


async def test_list_memos_pages_by_ten(client: AsyncClient) -> None:
    admin = await create_account(account_role=AccountRole.ADMIN)
    dispatch = await create_checkup_result_dispatch()
    memos = [await create_checkup_result_memo(dispatch=dispatch, account=admin) for _ in range(11)]

    response = await client.get(
        _url(dispatch), headers=await _headers(client, admin), params={"writer": "ADMIN", "page": 2}
    )

    data = response.json()["data"]
    assert _ids(data) == [memos[0].id]
    assert data["pageData"] == {"page": 2, "pages": 2, "size": 10, "total": 11}


async def test_list_memos_hospital_user_sees_hospital_memos_only(client: AsyncClient) -> None:
    user, dispatch = await _hospital_dispatch()
    hospital = await create_checkup_result_memo(
        dispatch=dispatch, writer_type=MemoWriterType.HOSPITAL
    )
    await create_checkup_result_memo(dispatch=dispatch, writer_type=MemoWriterType.ADMIN)

    response = await client.get(
        _url(dispatch), headers=await _headers(client, user), params={"writer": "ADMIN"}
    )

    # ADMIN 을 보내도 병원 메모만 본다 (기존과 같음)
    assert _ids(response.json()["data"]) == [hospital.id]
    assert response.json()["data"]["items"][0]["author"]["role"] == "ADMIN"


async def test_list_memos_without_writer_returns_400(client: AsyncClient) -> None:
    admin = await create_account(account_role=AccountRole.ADMIN)
    dispatch = await create_checkup_result_dispatch()

    response = await client.get(_url(dispatch), headers=await _headers(client, admin))

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_create_memo_sets_writer_by_role_and_returns_first_page(
    client: AsyncClient,
) -> None:
    user, dispatch = await _hospital_dispatch()

    response = await client.post(
        _url(dispatch), headers=await _headers(client, user), json={"memo": "재검 안내함"}
    )

    assert response.status_code == 200, response.text
    saved = await CheckupResultMemo.get(dispatch_id=dispatch.id)
    assert (saved.account_id, saved.writer_type, saved.memo) == (
        user.id,
        MemoWriterType.HOSPITAL,
        "재검 안내함",
    )
    data = response.json()["data"]
    assert _ids(data) == [saved.id]
    assert data["items"][0]["author"]["role"] == "HOSPITAL"


async def test_create_memo_by_admin_is_admin_memo(client: AsyncClient) -> None:
    admin = await create_account(account_role=AccountRole.ADMIN)
    dispatch = await create_checkup_result_dispatch()

    response = await client.post(
        _url(dispatch), headers=await _headers(client, admin), json={"memo": "확인"}
    )

    assert response.status_code == 200
    assert (await CheckupResultMemo.get(dispatch_id=dispatch.id)).writer_type == "ADMIN"


async def test_create_memo_without_memo_returns_400(client: AsyncClient) -> None:
    admin = await create_account(account_role=AccountRole.ADMIN)
    dispatch = await create_checkup_result_dispatch()

    response = await client.post(_url(dispatch), headers=await _headers(client, admin), json={})

    assert response.status_code == 400
    assert await CheckupResultMemo.all().count() == 0


async def test_delete_memo_deletes_own_memo_and_returns_first_page(client: AsyncClient) -> None:
    admin = await create_account(account_role=AccountRole.ADMIN)
    dispatch = await create_checkup_result_dispatch()
    mine = await create_checkup_result_memo(dispatch=dispatch, account=admin)
    other = await create_checkup_result_memo(dispatch=dispatch)

    response = await client.delete(_url(dispatch, mine.id), headers=await _headers(client, admin))

    assert response.status_code == 200, response.text
    assert _ids(response.json()["data"]) == [other.id]
    assert await CheckupResultMemo.filter(id=mine.id).exists() is False


async def test_delete_memo_of_other_returns_403(client: AsyncClient) -> None:
    admin = await create_account(account_role=AccountRole.ADMIN)
    dispatch = await create_checkup_result_dispatch()
    # 같은 관리자 구분이어도 남의 메모는 지우지 않는다
    other = await create_checkup_result_memo(dispatch=dispatch)

    response = await client.delete(_url(dispatch, other.id), headers=await _headers(client, admin))

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "MEMO_DELETE_DENIED"
    assert await CheckupResultMemo.filter(id=other.id).exists()


async def test_delete_memo_of_other_result_returns_404(client: AsyncClient) -> None:
    admin = await create_account(account_role=AccountRole.ADMIN)
    dispatch = await create_checkup_result_dispatch()
    elsewhere = await create_checkup_result_memo(account=admin)

    response = await client.delete(
        _url(dispatch, elsewhere.id), headers=await _headers(client, admin)
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "MEMO_NOT_FOUND"
    assert await CheckupResultMemo.filter(id=elsewhere.id).exists()


async def test_memos_other_center_returns_403(client: AsyncClient) -> None:
    center = await create_checkup_center()
    user = await create_account(account_role=AccountRole.USER, center_id=center.id)
    dispatch = await create_checkup_result_dispatch()
    memo = await create_checkup_result_memo(dispatch=dispatch, account=user)
    headers = await _headers(client, user)

    listed = await client.get(_url(dispatch), headers=headers, params={"writer": "HOSPITAL"})
    created = await client.post(_url(dispatch), headers=headers, json={"memo": "x"})
    deleted = await client.delete(_url(dispatch, memo.id), headers=headers)

    for response in (listed, created, deleted):
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "CENTER_ACCESS_DENIED"
    assert await CheckupResultMemo.all().count() == 1


async def test_memos_unknown_result_returns_404(client: AsyncClient) -> None:
    admin = await create_account(account_role=AccountRole.ADMIN)
    headers = await _headers(client, admin)

    listed = await client.get(
        "/api/v1/checkup-results/999999/memos", headers=headers, params={"writer": "ADMIN"}
    )
    created = await client.post(
        "/api/v1/checkup-results/999999/memos", headers=headers, json={"memo": "x"}
    )
    deleted = await client.delete("/api/v1/checkup-results/999999/memos/1", headers=headers)

    for response in (listed, created, deleted):
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "CHECKUP_RESULT_NOT_FOUND"


async def test_memos_no_token_returns_401(client: AsyncClient) -> None:
    listed = await client.get("/api/v1/checkup-results/1/memos", params={"writer": "ADMIN"})
    created = await client.post("/api/v1/checkup-results/1/memos", json={"memo": "x"})
    deleted = await client.delete("/api/v1/checkup-results/1/memos/1")

    assert (listed.status_code, created.status_code, deleted.status_code) == (401, 401, 401)


async def test_create_memo_records_audit_log_without_memo_text(client: AsyncClient) -> None:
    user, dispatch = await _hospital_dispatch()

    response = await client.post(
        _url(dispatch), headers=await _headers(client, user), json={"memo": "재검 안내함"}
    )

    assert response.status_code == 200, response.text
    saved = await CheckupResultMemo.get(dispatch_id=dispatch.id)
    log = await AuditLog.get(target_type=AuditTargetType.CHECKUP_RESULT_MEMO)
    assert (log.action, log.target_id, log.actor_account_id, log.center_id) == (
        AuditAction.CHECKUP_RESULT_MEMO_CREATED,
        str(saved.id),
        user.id,
        user.center_id,
    )
    assert log.after_value == {
        "checkup_result_id": dispatch.checkup_result_id,
        "writer_type": "HOSPITAL",
    }
    assert log.before_value is None


async def test_delete_memo_records_audit_log_without_memo_text(client: AsyncClient) -> None:
    admin = await create_account(account_role=AccountRole.ADMIN)
    dispatch = await create_checkup_result_dispatch()
    mine = await create_checkup_result_memo(dispatch=dispatch, account=admin)

    response = await client.delete(_url(dispatch, mine.id), headers=await _headers(client, admin))

    assert response.status_code == 200, response.text
    log = await AuditLog.get(target_type=AuditTargetType.CHECKUP_RESULT_MEMO)
    assert (log.action, log.target_id, log.actor_account_id) == (
        AuditAction.CHECKUP_RESULT_MEMO_DELETED,
        str(mine.id),
        admin.id,
    )
    assert log.before_value == {
        "checkup_result_id": dispatch.checkup_result_id,
        "writer_type": "ADMIN",
    }
    assert log.after_value is None


async def test_create_memo_audit_failure_saves_no_memo(
    client: AsyncClient, mocker: MockerFixture
) -> None:
    user, dispatch = await _hospital_dispatch()
    headers = await _headers(client, user)
    # 감사 기록이 실패하면 메모도 저장하지 않는다 (같은 트랜잭션).
    mocker.patch.object(AuditLogService, "record", side_effect=RuntimeError("audit failed"))

    response = await client.post(_url(dispatch), headers=headers, json={"memo": "재검 안내함"})

    assert response.status_code == 500
    assert await CheckupResultMemo.filter(dispatch_id=dispatch.id).count() == 0


async def test_delete_memo_audit_failure_keeps_memo(
    client: AsyncClient, mocker: MockerFixture
) -> None:
    admin = await create_account(account_role=AccountRole.ADMIN)
    dispatch = await create_checkup_result_dispatch()
    mine = await create_checkup_result_memo(dispatch=dispatch, account=admin)
    headers = await _headers(client, admin)
    # 감사 기록이 실패하면 메모도 지우지 않는다 (같은 트랜잭션).
    mocker.patch.object(AuditLogService, "record", side_effect=RuntimeError("audit failed"))

    response = await client.delete(_url(dispatch, mine.id), headers=headers)

    assert response.status_code == 500
    assert await CheckupResultMemo.filter(id=mine.id).exists()
