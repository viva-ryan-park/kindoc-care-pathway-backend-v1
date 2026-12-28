"""메시지허브 클라이언트 — DB 오류를 MsgHubRequestError 로 바꾸는지 (DB 없음)."""

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from tortoise.exceptions import OperationalError

from app.integrations.msghub import client as client_module
from app.integrations.msghub.client import MsgHubClient, MsgHubMessage
from app.integrations.msghub.exceptions import MsgHubRequestError


class _BrokenUmsMsg:
    """모든 쿼리가 DB 오류를 낸다."""

    # 로그 테이블을 읽기 전에 UMS_MSG 쿼리에서 먼저 실패한다
    _meta = SimpleNamespace(db=None)

    @staticmethod
    async def create(**_: Any) -> None:
        raise OperationalError("연결 끊김")

    @staticmethod
    def filter(**_: Any) -> _BrokenUmsMsg:
        return _BrokenUmsMsg()

    async def values_list(self, *_: Any, **__: Any) -> None:
        raise OperationalError("연결 끊김")

    async def delete(self) -> None:
        raise OperationalError("연결 끊김")


@pytest.fixture(autouse=True)
def _broken_table(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(client_module, "UmsMsg", _BrokenUmsMsg)


async def test_register_db_error_raises_request_error() -> None:
    message = MsgHubMessage(
        client_key="evs-test-1",  # pragma: allowlist secret
        template_code="EVAL_SEND",
        phone="01012345678",
        kv={},
        req_date=datetime(2026, 12, 22, 5, tzinfo=UTC),
    )

    with pytest.raises(MsgHubRequestError) as error:
        await MsgHubClient(enabled=True).register(message)

    assert error.value.action == "register"


async def test_find_pending_db_error_raises_request_error() -> None:
    with pytest.raises(MsgHubRequestError) as error:
        await MsgHubClient(enabled=True).find_pending_client_keys(["evs-test-1"])

    assert error.value.action == "find_pending"


async def test_delete_pending_db_error_raises_request_error() -> None:
    with pytest.raises(MsgHubRequestError) as error:
        await MsgHubClient(enabled=True).delete_pending(["evs-test-1"])

    assert error.value.action == "delete_pending"


async def test_find_results_db_error_raises_request_error() -> None:
    with pytest.raises(MsgHubRequestError) as error:
        await MsgHubClient(enabled=True).find_results(["evs-test-1"], [])

    assert error.value.action == "find_results"


async def test_find_registered_db_error_raises_request_error() -> None:
    with pytest.raises(MsgHubRequestError) as error:
        await MsgHubClient(enabled=True).find_registered_client_keys(["evs-test-1"], [])

    assert error.value.action == "find_registered"


async def test_find_registered_disabled_or_empty_returns_empty() -> None:
    disabled = MsgHubClient(enabled=False)

    assert await disabled.find_registered_client_keys(["evs-test-1"], []) == set()
    assert await MsgHubClient(enabled=True).find_registered_client_keys([], []) == set()
