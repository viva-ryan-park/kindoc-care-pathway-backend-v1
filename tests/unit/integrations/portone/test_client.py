"""포트원 클라이언트 — httpx.MockTransport 로 HTTP 를 흉내 낸다."""

import json
import traceback
from collections.abc import Iterator
from datetime import date
from typing import Any

import httpx
import pytest
from loguru import logger

from app.integrations.portone.client import PortoneClient
from app.integrations.portone.exceptions import PortoneRequestError

_KEY = "unit-test-only-portone-key"  # pragma: allowlist secret
_SECRET = "unit-test-only-portone-secret"  # pragma: allowlist secret
_TOKEN = "unit-test-only-portone-token"  # pragma: allowlist secret
_ID = "imp_123456789012"
_PERSON = {
    "imp_uid": _ID,
    "certified": True,
    "name": "홍길동",
    "birthday": "1980-01-02",
    "gender": "male",
    "phone": "01012345678",
    "unique_key": "연계 정보",
}


class _FakePortone:
    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.responses: dict[str, httpx.Response] = {
            "POST": httpx.Response(200, json={"code": 0, "response": {"access_token": _TOKEN}}),
            "GET": httpx.Response(200, json={"code": 0, "response": _PERSON}),
            "DELETE": httpx.Response(200, json={"code": 0, "response": _PERSON}),
        }

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.responses[request.method]

    def calls(self) -> list[tuple[str, str]]:
        return [(request.method, str(request.url)) for request in self.requests]


@pytest.fixture
def portone() -> _FakePortone:
    return _FakePortone()


@pytest.fixture
def logs() -> Iterator[list[str]]:
    lines: list[str] = []
    # httpx 가 남기는 로그는 빼고 우리 로그만 본다
    handler_id = logger.add(lines.append, format="{message} {extra}", filter="app")
    yield lines
    logger.remove(handler_id)


def _client(portone: _FakePortone, **overrides: Any) -> PortoneClient:
    values: dict[str, Any] = {
        "api_key": _KEY,
        "api_secret": _SECRET,
        "connect_timeout_seconds": 3,
        "read_timeout_seconds": 10,
        "delete_after_read": False,
        "transport": httpx.MockTransport(portone.handle),
    }
    return PortoneClient(**(values | overrides))


async def test_get_certification_returns_person(portone: _FakePortone) -> None:
    certification = await _client(portone).get_certification(_ID)

    assert (certification.name, certification.birthday) == ("홍길동", date(1980, 1, 2))
    assert (certification.gender, certification.phone) == ("male", "01012345678")
    assert portone.calls() == [
        ("POST", "https://api.iamport.kr/users/getToken"),
        ("GET", f"https://api.iamport.kr/certifications/{_ID}"),
    ]
    token_request, read_request = portone.requests
    assert json.loads(token_request.content) == {"imp_key": _KEY, "imp_secret": _SECRET}
    assert read_request.headers["Authorization"] == _TOKEN


async def test_get_certification_deletes_after_read(portone: _FakePortone) -> None:
    certification = await _client(portone, delete_after_read=True).get_certification(_ID)

    assert certification.name == "홍길동"
    assert portone.calls()[-1] == ("DELETE", f"https://api.iamport.kr/certifications/{_ID}")
    assert portone.requests[-1].headers["Authorization"] == _TOKEN


async def test_get_certification_delete_failure_raises(portone: _FakePortone) -> None:
    portone.responses["DELETE"] = httpx.Response(500)

    with pytest.raises(PortoneRequestError) as error:
        await _client(portone, delete_after_read=True).get_certification(_ID)

    assert error.value.status_code == 500


@pytest.mark.parametrize(
    ("method", "response"),
    [
        ("POST", httpx.Response(401, json={"code": -1, "response": None})),
        ("POST", httpx.Response(200, json={"code": -1, "message": "실패", "response": None})),
        ("GET", httpx.Response(404, json={"code": -1, "response": None})),
        ("GET", httpx.Response(200, text="not json")),
        ("GET", httpx.Response(200, json={"code": 1, "response": _PERSON})),
    ],
)
async def test_get_certification_failed_response_raises(
    portone: _FakePortone, method: str, response: httpx.Response
) -> None:
    portone.responses[method] = response

    with pytest.raises(PortoneRequestError) as error:
        await _client(portone).get_certification(_ID)

    assert error.value.status_code == response.status_code


@pytest.mark.parametrize(
    "changed",
    [
        {"certified": False},
        {"certified": None},
        {"name": ""},
        {"birthday": None},
        {"gender": None},
        # 통신사 승인을 받지 않은 가맹점
        {"phone": None},
    ],
)
async def test_get_certification_incomplete_person_raises(
    portone: _FakePortone, changed: dict[str, Any]
) -> None:
    portone.responses["GET"] = httpx.Response(200, json={"code": 0, "response": _PERSON | changed})

    with pytest.raises(PortoneRequestError):
        await _client(portone).get_certification(_ID)


async def test_get_certification_timeout_raises(portone: _FakePortone) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("느림", request=request)

    client = _client(portone, transport=httpx.MockTransport(handle))

    with pytest.raises(PortoneRequestError) as error:
        await client.get_certification(_ID)

    assert error.value.status_code is None


@pytest.mark.parametrize(
    "certification_id", ["", "../users", "imp_1/../../payments", "imp_1?x=1", "a" * 101, "imp_1\n"]
)
async def test_get_certification_malformed_id_is_not_sent(
    portone: _FakePortone, certification_id: str
) -> None:
    with pytest.raises(PortoneRequestError):
        await _client(portone).get_certification(certification_id)

    assert portone.requests == []


@pytest.mark.parametrize("missing", [{"api_key": None}, {"api_secret": None}, {"api_key": ""}])
async def test_get_certification_without_key_is_not_sent(
    portone: _FakePortone, missing: dict[str, Any]
) -> None:
    client = _client(portone, **missing)

    assert client.enabled is False
    with pytest.raises(PortoneRequestError):
        await client.get_certification(_ID)
    assert portone.requests == []


@pytest.mark.parametrize(
    "failed",
    [
        httpx.Response(200, json={"code": 0, "response": _PERSON | {"certified": False}}),
        httpx.Response(404, json={"code": -1, "response": None}),
    ],
)
async def test_get_certification_does_not_expose_identity_or_keys(
    portone: _FakePortone, logs: list[str], failed: httpx.Response
) -> None:
    certification = await _client(portone).get_certification(_ID)
    portone.responses["GET"] = failed
    with pytest.raises(PortoneRequestError) as error:
        await _client(portone).get_certification(_ID)

    # 오류가 처리되지 않고 로그로 나가도 개인정보가 없어야 한다
    text = "".join([*logs, repr(certification), *traceback.format_exception(error.value)])
    assert "portone_certification_read" in text
    assert "portone_request_failed" in text
    for hidden in ("홍길동", "1980", "01012345678", "연계 정보", _KEY, _SECRET, _TOKEN, _ID):
        assert hidden not in text
