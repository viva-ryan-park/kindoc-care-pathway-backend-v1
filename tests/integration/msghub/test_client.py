"""메시지허브 클라이언트 통합 테스트 — 테스트 DB 의 UMS_MSG 에 쓰고 지운다 (실제 msg_hub 아님)."""

import json
from datetime import UTC, date, datetime

import pytest
from fastapi import FastAPI

from app.integrations.msghub.client import MsgHubClient, MsgHubMessage
from app.integrations.msghub.exceptions import MsgHubRequestError
from app.integrations.msghub.models import UmsMsg
from app.lib.timezones import KST

_CLIENT = MsgHubClient(enabled=True)


def _message(client_key: str = "evs-test-1") -> MsgHubMessage:
    return MsgHubMessage(
        client_key=client_key,
        template_code="EVAL_SEND",
        phone="01012345678",
        kv={"name": "홍길동", "evaluation_checkup": "공복혈당"},
        req_date=datetime(2026, 12, 22, 14, 0, tzinfo=KST),
    )


async def test_register_saves_ready_row_in_utc(app: FastAPI) -> None:
    registered = await _CLIENT.register(_message())

    saved = await UmsMsg.get(client_key="evs-test-1")  # pragma: allowlist secret
    assert registered is True
    assert (
        saved.traffic_type,
        saved.msg_status,
        saved.template_code,
        saved.phone,
        json.loads(saved.kv_json or ""),
        saved.req_date,
    ) == (
        "normal",
        "ready",
        "EVAL_SEND",
        "01012345678",
        {"name": "홍길동", "evaluation_checkup": "공복혈당"},
        datetime(2026, 12, 22, 5, 0, tzinfo=UTC),
    )
    # 한글은 그대로 넣는다 (기존과 같음)
    assert "홍길동" in (saved.kv_json or "")


async def test_register_same_key_raises_request_error(app: FastAPI) -> None:
    await _CLIENT.register(_message())

    with pytest.raises(MsgHubRequestError):
        await _CLIENT.register(_message())


async def test_find_pending_and_delete_pending_skip_taken_rows(app: FastAPI) -> None:
    await _CLIENT.register(_message("evs-test-1"))
    await _CLIENT.register(_message("evs-test-2"))
    # 에이전트가 가져간 줄
    taken = "evs-test-2"  # pragma: allowlist secret
    await UmsMsg.filter(client_key=taken).update(msg_status="request")

    pending = await _CLIENT.find_pending_client_keys(["evs-test-1", "evs-test-2", "evs-test-3"])
    deleted = await _CLIENT.delete_pending(["evs-test-1", "evs-test-2"])

    assert (pending, deleted) == ({"evs-test-1"}, 1)
    assert [row.client_key for row in await UmsMsg.all()] == ["evs-test-2"]


async def test_disabled_client_skips_without_touching_table(app: FastAPI) -> None:
    client = MsgHubClient(enabled=False)

    registered = await client.register(_message())
    pending = await client.find_pending_client_keys(["evs-test-1"])
    deleted = await client.delete_pending(["evs-test-1"])

    assert (registered, pending, deleted) == (False, set(), 0)
    assert await UmsMsg.all().count() == 0


async def test_empty_keys_return_without_query(app: FastAPI) -> None:
    assert (await _CLIENT.find_pending_client_keys([]), await _CLIENT.delete_pending([])) == (
        set(),
        0,
    )


async def test_find_results_reads_complete_rows_and_existing_log_tables(app: FastAPI) -> None:
    db = UmsMsg._meta.db
    await db.execute_script("CREATE TABLE `UMS_LOG_209912` LIKE `UMS_MSG`")
    try:
        await _CLIENT.register(_message("evs-test-1"))
        await _CLIENT.register(_message("evs-test-2"))
        done, sent = "evs-test-1", "evs-test-2"  # pragma: allowlist secret
        await UmsMsg.filter(client_key=done).update(msg_status="complete", done_code="10000")
        await UmsMsg.filter(client_key=sent).update(msg_status="request")
        await db.execute_script(
            "INSERT INTO `UMS_LOG_209912` (CLIENT_KEY, TRAFFIC_TYPE, MSG_STATUS, REQ_DATE,"
            " TEMPLATE_CODE, DONE_CODE) VALUES"
            " ('evs-test-3', 'normal', 'complete', '2099-12-01', 'EVAL_SEND', '32120')"
        )

        # 209911 표는 없어 건너뛴다. 결과가 아직 없는 evs-test-2 는 빠진다
        results = await _CLIENT.find_results(
            ["evs-test-1", "evs-test-2", "evs-test-3"], [date(2099, 11, 1), date(2099, 12, 1)]
        )
    finally:
        await db.execute_script("DROP TABLE `UMS_LOG_209912`")

    assert results == {"evs-test-1": "10000", "evs-test-3": "32120"}


async def test_find_results_disabled_or_empty_returns_empty(app: FastAPI) -> None:
    assert await MsgHubClient(enabled=False).find_results(["evs-test-1"], [date(2099, 12, 1)]) == {}
    assert await _CLIENT.find_results([], [date(2099, 12, 1)]) == {}
