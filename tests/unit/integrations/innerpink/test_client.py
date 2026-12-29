"""AI 서버(이너핑크) 클라이언트 — httpx.MockTransport 로 HTTP 를 흉내 낸다."""

import json
from collections.abc import Callable, Iterator
from datetime import date
from typing import Any

import httpx
import pytest
from loguru import logger
from pytest_mock import MockerFixture

from app.integrations.innerpink.client import InnerpinkClient
from app.integrations.innerpink.exceptions import InnerpinkNotFoundError, InnerpinkRequestError
from app.integrations.innerpink.schemas import QueueEvaluationCheckupDetail, QueueRequest

_API_KEY = "unit-test-only-innerpink-key"  # pragma: allowlist secret
_RESULT_KEY = "3f2b8c1e-9a4d-4c7b-8e21-5d6f0a9b1c2d"

Handler = Callable[[httpx.Request], httpx.Response]


@pytest.fixture(autouse=True)
def no_backoff(mocker: MockerFixture) -> None:
    mocker.patch("app.integrations.innerpink.client.asyncio.sleep", mocker.AsyncMock())


@pytest.fixture
def logs() -> Iterator[list[dict[str, object]]]:
    records: list[dict[str, object]] = []
    handler_id = logger.add(
        lambda message: records.append(
            {"event": message.record["message"], **message.record["extra"]}
        ),
        level="INFO",
    )
    yield records
    logger.remove(handler_id)


def _client(handler: Handler, *, retry_count: int = 2) -> InnerpinkClient:
    return InnerpinkClient(
        base_url="https://innerpink.test/",
        api_key=_API_KEY,
        connect_timeout_seconds=3,
        read_timeout_seconds=10,
        retry_count=retry_count,
        transport=httpx.MockTransport(handler),
    )


def _request() -> QueueRequest:
    return QueueRequest(
        examinee_id=_RESULT_KEY,
        transaction_id="enq_20261218_abc",
        name="홍길동",
        birthday=date(1980, 1, 2),
        gender=1,
        center_name="강남센터",
        center_code="H00007",
        checkup_date=date(2026, 12, 1),
        checkup_type="TOTAL",
        checkup_details=[
            QueueEvaluationCheckupDetail(
                small_checkup_code="CH131",
                small_checkup_name="공복혈당",
                middle_checkup_code="EX01",
                middle_checkup_name="혈액검사",
                large_checkup_code="CA1",
                large_checkup_name="검체검사",
                value="105",
                unit="mg/dL",
                is_positive=None,
                male_min=70.0,
                male_max=99.0,
                female_min=70.0,
                female_max=99.0,
                basic_graph_type=0,
                detail_graph_type=1,
                is_warning=True,
                is_evaluation_use=False,
                evaluation_name=None,
                evaluation_group=None,
                evaluation_sub_group=None,
                evaluation_ranges=[],
            )
        ],
    )


def _answer(*status_codes: int) -> tuple[Handler, list[httpx.Request]]:
    """보낸 요청을 모으고, 차례대로 주어진 상태 코드로 답한다."""
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(status_codes[len(sent) - 1], json={"state": "enqueued"})

    return handler, sent


async def test_enqueue_puts_body_with_authorization_header() -> None:
    handler, sent = _answer(200)

    await _client(handler).enqueue(_request())

    [request] = sent
    assert (request.method, str(request.url)) == ("PUT", "https://innerpink.test/queue/enqueue")
    # Bearer 없이 키 그대로
    assert request.headers["Authorization"] == _API_KEY
    body = json.loads(request.content)
    assert body["examinee_id"] == _RESULT_KEY
    assert body["transaction_id"] == "enq_20261218_abc"
    assert body["birthday"] == "1980-01-02"
    assert body["checkup_date"] == "2026-12-01"
    assert body["user_key"] is None
    assert body["criteria_included"] is True
    assert body["checkup_details"][0]["small_checkup_code"] == "CH131"


async def test_re_enqueue_puts_to_re_enqueue_path() -> None:
    handler, sent = _answer(200)

    await _client(handler).re_enqueue(_request())

    assert sent[0].url.path == "/queue/re-enqueue"


async def test_re_enqueue_not_found_raises_not_found_without_retry() -> None:
    handler, sent = _answer(404)
    client = _client(handler)

    with pytest.raises(InnerpinkNotFoundError) as error:
        await client.re_enqueue(_request())

    assert error.value.status_code == 404
    assert len(sent) == 1


@pytest.mark.parametrize("status_code", [502, 503, 504])
async def test_gateway_error_retries_then_succeeds(status_code: int) -> None:
    handler, sent = _answer(status_code, status_code, 200)

    await _client(handler).enqueue(_request())

    assert len(sent) == 3


async def test_gateway_error_gives_up_after_retry_count() -> None:
    handler, sent = _answer(503, 503, 503)

    with pytest.raises(InnerpinkRequestError) as error:
        await _client(handler).enqueue(_request())

    assert error.value.status_code == 503
    assert not isinstance(error.value, InnerpinkNotFoundError)
    # 처음 1번 + 다시 2번
    assert len(sent) == 3


@pytest.mark.parametrize("status_code", [400, 401, 429, 500])
async def test_other_error_fails_without_retry(status_code: int) -> None:
    handler, sent = _answer(status_code)

    with pytest.raises(InnerpinkRequestError) as error:
        await _client(handler).enqueue(_request())

    assert error.value.status_code == status_code
    assert len(sent) == 1


@pytest.mark.parametrize("failure", [httpx.ConnectError, httpx.ConnectTimeout])
async def test_connect_failure_retries(failure: type[httpx.TransportError]) -> None:
    attempts: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts.append(request)
        if len(attempts) < 3:
            raise failure("연결 안 됨", request=request)
        return httpx.Response(200)

    await _client(handler).enqueue(_request())

    assert len(attempts) == 3


async def test_connect_failure_gives_up_with_no_status() -> None:
    attempts: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts.append(request)
        raise httpx.ConnectError("연결 안 됨", request=request)

    with pytest.raises(InnerpinkRequestError) as error:
        await _client(handler, retry_count=1).enqueue(_request())

    assert error.value.status_code is None
    assert len(attempts) == 2


async def test_read_timeout_fails_without_retry() -> None:
    # AI 서버가 이미 받았을 수 있어 다시 보내지 않는다 (같은 요청이 겹치지 않게)
    attempts: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts.append(request)
        raise httpx.ReadTimeout("응답 없음", request=request)

    with pytest.raises(InnerpinkRequestError):
        await _client(handler).enqueue(_request())

    assert len(attempts) == 1


async def test_success_logs_one_line_without_body_or_key(logs: list[dict[str, object]]) -> None:
    handler, _ = _answer(503, 200)

    await _client(handler).enqueue(_request())

    [line] = [log for log in logs if str(log["event"]).startswith("innerpink_")]
    assert line["event"] == "innerpink_request_sent"
    assert line["kind"] == "enqueue"
    assert line["result_key"] == _RESULT_KEY
    assert line["transaction_id"] == "enq_20261218_abc"
    assert (line["status"], line["attempt_count"]) == (200, 2)
    assert isinstance(line["duration_ms"], int)
    text = repr(line)
    assert _API_KEY not in text
    assert "홍길동" not in text


async def test_failure_logs_warning(logs: list[dict[str, object]]) -> None:
    handler, _ = _answer(500)

    with pytest.raises(InnerpinkRequestError):
        await _client(handler).enqueue(_request())

    [line] = [log for log in logs if str(log["event"]).startswith("innerpink_")]
    assert (line["event"], line["status"]) == ("innerpink_request_failed", 500)


def _answer_body(status_code: int, **body: Any) -> tuple[Handler, list[httpx.Request]]:
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(status_code, json=body)

    return handler, sent


async def test_regenerate_evaluation_sends_ids_as_query_without_body() -> None:
    handler, sent = _answer_body(200, success=True)

    await _client(handler).regenerate_evaluation(_RESULT_KEY, "rgn_20261221_abc")

    [request] = sent
    assert (request.method, request.url.path) == ("PUT", "/finding-classification/regenerate")
    assert dict(request.url.params) == {
        "examinee_id": _RESULT_KEY,
        "transaction_id": "rgn_20261221_abc",
    }
    assert request.headers["Authorization"] == _API_KEY
    assert request.content == b""


@pytest.mark.parametrize("body", [{"success": False}, {}, {"success": "true"}])
async def test_regenerate_evaluation_without_success_raises(body: dict[str, Any]) -> None:
    handler, _ = _answer_body(200, **body)

    with pytest.raises(InnerpinkRequestError) as error:
        await _client(handler).regenerate_evaluation(_RESULT_KEY, "rgn_1")

    assert not isinstance(error.value, InnerpinkNotFoundError)
    assert error.value.status_code == 200


async def test_regenerate_evaluation_non_json_body_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>ok</html>")

    with pytest.raises(InnerpinkRequestError):
        await _client(handler).regenerate_evaluation(_RESULT_KEY, "rgn_1")


async def test_regenerate_evaluation_not_found_raises_not_found() -> None:
    handler, _ = _answer_body(404)

    with pytest.raises(InnerpinkNotFoundError):
        await _client(handler).regenerate_evaluation(_RESULT_KEY, "rgn_1")


async def _regenerate_error(handler: Handler, retry_count: int | None = 0) -> InnerpinkRequestError:
    with pytest.raises(InnerpinkRequestError) as error:
        await _client(handler).regenerate_evaluation(_RESULT_KEY, "rgn_1", retry_count=retry_count)
    return error.value


@pytest.mark.parametrize(
    ("status_code", "is_unaccepted"),
    [
        (400, True),
        (404, True),
        (503, True),
        (202, False),
        (302, False),
        (500, False),
        (502, False),
        (504, False),
    ],
)
async def test_regenerate_evaluation_tells_if_server_surely_refused(
    status_code: int, is_unaccepted: bool
) -> None:
    # 받았을 수 있는 응답을 거절로 보면 같은 요청을 겹쳐 보낸다
    handler, _ = _answer_body(status_code)

    assert (await _regenerate_error(handler)).is_unaccepted is is_unaccepted


@pytest.mark.parametrize(
    ("body", "is_unaccepted"), [({"success": False}, True), ({}, False), ({"success": "x"}, False)]
)
async def test_regenerate_evaluation_failure_body_is_refusal(
    body: dict[str, Any], is_unaccepted: bool
) -> None:
    handler, _ = _answer_body(200, **body)

    assert (await _regenerate_error(handler)).is_unaccepted is is_unaccepted


@pytest.mark.parametrize(
    ("failure", "is_unaccepted"),
    [
        (httpx.ConnectError, True),
        (httpx.ConnectTimeout, True),
        (httpx.ReadTimeout, False),
        (httpx.RemoteProtocolError, False),
    ],
)
async def test_regenerate_evaluation_connection_failure_is_refusal(
    failure: type[httpx.TransportError], is_unaccepted: bool
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise failure("failed", request=request)

    assert (await _regenerate_error(handler)).is_unaccepted is is_unaccepted


@pytest.mark.parametrize(("retry_count", "sent_count"), [(0, 1), (None, 3)])
async def test_regenerate_evaluation_retry_count_replaces_setting(
    retry_count: int | None, sent_count: int
) -> None:
    handler, sent = _answer_body(503)

    await _regenerate_error(handler, retry_count)

    assert len(sent) == sent_count
