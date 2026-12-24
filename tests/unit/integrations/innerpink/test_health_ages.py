"""건강나이 클라이언트 — httpx.MockTransport 로 HTTP 를 흉내 낸다."""

from collections.abc import Callable, Iterator
from datetime import date
from typing import Any

import httpx
import pytest
from loguru import logger

from app.integrations.innerpink.exceptions import InnerpinkRequestError
from app.integrations.innerpink.health_ages import HealthAgeClient, HealthAgeRequest

_API_KEY = "unit-test-only-innerpink-key"  # pragma: allowlist secret
_RESULT_KEY = "3f2b8c1e-9a4d-4c7b-8e21-5d6f0a9b1c2d"
_REQUEST = HealthAgeRequest(
    birthday=date(1980, 1, 2), gender=1, checkup_date=date(2026, 12, 1), checkup_details=[]
)
_BODY = {
    "chrono_age": 46,
    "organs": {
        "hepato": {
            "prediction": {"pred_age": 49.3, "variance": 2.1, "scaled_age": 50.1},
            "ranking": {"rank": 37, "best_age": -8, "min_stats": -8.2, "max_stats": 9.6},
        },
        "nephro": None,
    },
}


@pytest.fixture
def logs() -> Iterator[list[dict[str, Any]]]:
    records: list[dict[str, Any]] = []
    handler_id = logger.add(
        lambda message: records.append(
            {"event": message.record["message"], **message.record["extra"]}
        ),
        level="INFO",
        # httpx 가 남기는 로그는 빼고 우리 로그만 본다
        filter="app",
    )
    yield records
    logger.remove(handler_id)


def _client(
    handler: Callable[[httpx.Request], httpx.Response], base_url: str | None = "https://result.test"
) -> HealthAgeClient:
    return HealthAgeClient(
        base_url=base_url,
        api_key=_API_KEY,
        connect_timeout_seconds=3,
        read_timeout_seconds=10,
        transport=httpx.MockTransport(handler),
    )


async def test_compute_returns_organs_and_logs_without_health_data(
    logs: list[dict[str, Any]],
) -> None:
    response = await _client(lambda request: httpx.Response(200, json=_BODY)).compute(
        _REQUEST, result_key=_RESULT_KEY
    )

    hepato = response.organs["hepato"]
    assert hepato is not None
    assert hepato.ranking is not None
    assert (hepato.prediction.scaled_age, hepato.ranking.rank, hepato.ranking.best_age) == (
        50.1,
        37,
        -8,
    )
    assert response.organs["nephro"] is None
    [log] = logs
    assert log.pop("duration_ms") >= 0
    assert log == {
        "event": "innerpink_request_sent",
        "kind": "health_age",
        "result_key": _RESULT_KEY,
        "status": 200,
    }


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(401),
        httpx.Response(503),
        httpx.Response(200, text="not json"),
        httpx.Response(200, json={"organs": {"hepato": {"prediction": {}}}}),
    ],
)
async def test_compute_bad_response_raises_without_retry(
    logs: list[dict[str, Any]], response: httpx.Response
) -> None:
    requests: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return response

    with pytest.raises(InnerpinkRequestError) as error:
        await _client(handle).compute(_REQUEST, result_key=_RESULT_KEY)

    assert error.value.status_code == response.status_code
    assert (len(requests), [log["event"] for log in logs]) == (1, ["innerpink_request_failed"])


async def test_compute_timeout_raises() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("느림", request=request)

    with pytest.raises(InnerpinkRequestError) as error:
        await _client(handle).compute(_REQUEST, result_key=_RESULT_KEY)

    assert error.value.status_code is None


@pytest.mark.parametrize("base_url", [None, ""])
async def test_compute_without_url_is_disabled(base_url: str | None) -> None:
    client = _client(lambda request: httpx.Response(200, json=_BODY), base_url)

    assert client.enabled is False
    with pytest.raises(InnerpinkRequestError):
        await client.compute(_REQUEST, result_key=_RESULT_KEY)
