"""요청 ID, 에러 응답 모양, 처리하지 못한 예외(500), Sentry trackingId (규약 §4, §5)."""

from collections.abc import Callable, Iterator
from typing import TYPE_CHECKING, Any

import pytest
import sentry_sdk
from fastapi import FastAPI
from httpx import AsyncClient
from sentry_sdk.envelope import Envelope
from sentry_sdk.transport import Transport
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.exceptions import BadGatewayError
from app.core.schemas import RequestSchema
from tests.unit.core.conftest import MakeApp

if TYPE_CHECKING:
    from loguru import Record

_GENERIC_SERVER_MESSAGE = "일시적인 오류가 발생했습니다. 문제가 계속되면 고객센터로 문의해 주세요."


class _Body(RequestSchema):
    count: int


def _add_test_routes(app: FastAPI) -> FastAPI:
    async def unhandled() -> None:
        raise RuntimeError("내부 정보가 담긴 메시지")

    async def bad_gateway() -> None:
        raise BadGatewayError

    async def teapot() -> None:
        raise StarletteHTTPException(status_code=418, detail="teapot")

    async def validate(body: _Body) -> int:
        return body.count

    app.add_api_route("/test/unhandled", unhandled)
    app.add_api_route("/test/bad-gateway", bad_gateway)
    app.add_api_route("/test/teapot", teapot)
    app.add_api_route("/test/validate", validate, methods=["POST"])
    return app


@pytest.fixture
def client(make_app: MakeApp, make_client: Callable[[FastAPI], AsyncClient]) -> AsyncClient:
    return make_client(_add_test_routes(make_app()))


class _MemoryTransport(Transport):
    """Sentry 로 보내지 않고 이벤트를 모은다."""

    def __init__(self) -> None:
        super().__init__()
        self.events: list[dict[str, Any]] = []

    def capture_envelope(self, envelope: Envelope) -> None:
        event = envelope.get_event()
        if event is not None:
            self.events.append(dict(event))


@pytest.fixture
def start_sentry() -> Iterator[Callable[[], _MemoryTransport]]:
    """앱을 만든 뒤 호출해서 Sentry 를 켠다.

    운영(main.create_app)과 같은 순서 — 로깅 설정 다음에 Sentry — 여야 Sentry 의 loguru 연동이
    살아 있어, "로그가 먼저 이벤트로 나가 trackingId 가 비는" 문제를 이 테스트가 잡는다.
    """

    def _start() -> _MemoryTransport:
        transport = _MemoryTransport()
        sentry_sdk.init(dsn="http://public@sentry.invalid/1", transport=transport)
        return transport

    yield _start
    sentry_sdk.init()  # DSN 없이 다시 초기화해 끈다


async def test_response_has_generated_request_id_when_header_missing(client: AsyncClient) -> None:
    response = await client.get("/health")

    request_id = response.headers["X-Request-ID"]
    assert len(request_id) == 32  # uuid4 hex
    assert response.json()["meta"]["requestId"] == request_id


async def test_valid_incoming_request_id_is_kept(client: AsyncClient) -> None:
    response = await client.get("/health", headers={"X-Request-ID": "client-req.123"})

    assert response.headers["X-Request-ID"] == "client-req.123"


@pytest.mark.parametrize("received", ["has space", "a" * 129, "줄바꿈\n"])
async def test_invalid_incoming_request_id_is_replaced(client: AsyncClient, received: str) -> None:
    # 로그에 그대로 찍히는 값이라 형식이 이상하면 쓰지 않는다 (로그 위조 방지).
    response = await client.get("/health", headers={b"X-Request-ID": received.encode()})

    assert response.headers["X-Request-ID"] != received
    assert len(response.headers["X-Request-ID"]) == 32


async def test_unknown_path_returns_404_envelope(client: AsyncClient) -> None:
    response = await client.get("/nope")

    assert response.status_code == 404
    body = response.json()
    assert body["success"] is False
    assert body["error"]["code"] == "NOT_FOUND"


async def test_wrong_method_returns_405_with_allow_header(client: AsyncClient) -> None:
    response = await client.delete("/health")

    assert response.status_code == 405
    assert response.json()["error"]["code"] == "METHOD_NOT_ALLOWED"
    assert response.headers["Allow"] == "GET"


async def test_other_http_error_keeps_status_and_detail(client: AsyncClient) -> None:
    response = await client.get("/test/teapot")

    assert response.status_code == 418
    assert response.json()["error"] | {"trackingId": None} == {
        "code": "HTTP_418",
        "message": "teapot",
        "trackingId": None,
        "details": None,
    }


async def test_validation_error_details_do_not_echo_input(client: AsyncClient) -> None:
    response = await client.post("/test/validate", json={"count": "secret-value"})

    assert response.status_code == 400
    [detail] = response.json()["error"]["details"]
    # 요청 값(input)은 응답에 되돌려 보내지 않는다 — 위치, 메시지, 종류만.
    assert set(detail) == {"loc", "msg", "type"}
    assert "secret-value" not in response.text


async def test_unhandled_exception_returns_generic_500_with_request_id(
    client: AsyncClient,
) -> None:
    response = await client.get("/test/unhandled")

    assert response.status_code == 500
    body = response.json()
    assert body["error"]["code"] == "INTERNAL_SERVER_ERROR"
    assert body["error"]["message"] == _GENERIC_SERVER_MESSAGE
    assert "내부 정보" not in response.text
    assert body["meta"]["requestId"] == response.headers["X-Request-ID"]


async def test_unhandled_exception_is_logged_once_with_request_context(
    make_app: MakeApp,
    make_client: Callable[[FastAPI], AsyncClient],
    capture_logs: Callable[[], list[Record]],
) -> None:
    client = make_client(_add_test_routes(make_app()))
    records = capture_logs()

    response = await client.get("/test/unhandled")

    errors = [record for record in records if record["level"].name == "ERROR"]
    assert [record["message"] for record in errors] == ["unhandled_exception"]
    assert errors[0]["extra"]["request_id"] == response.headers["X-Request-ID"]
    assert errors[0]["exception"] is not None
    access_logs = [record for record in records if record["message"] == "http_request"]
    assert access_logs[0]["extra"]["status"] == 500


async def test_health_success_is_not_access_logged(
    make_app: MakeApp,
    make_client: Callable[[FastAPI], AsyncClient],
    capture_logs: Callable[[], list[Record]],
) -> None:
    client = make_client(make_app())
    records = capture_logs()

    await client.get("/health")
    await client.get("/nope")

    access_paths = [
        record["extra"]["path"] for record in records if record["message"] == "http_request"
    ]
    assert access_paths == ["/nope"]


async def test_server_error_tracking_id_matches_single_sentry_event(
    make_app: MakeApp,
    make_client: Callable[[FastAPI], AsyncClient],
    start_sentry: Callable[[], _MemoryTransport],
) -> None:
    client = make_client(_add_test_routes(make_app()))
    transport = start_sentry()

    tracking_ids = []
    for path, status_code in (("/test/unhandled", 500), ("/test/bad-gateway", 502)):
        response = await client.get(path)
        assert response.status_code == status_code
        tracking_ids.append(response.json()["error"]["trackingId"])
    sentry_sdk.flush()

    # 같은 예외가 로그·Starlette 연동·핸들러에서 여러 번 보고돼도 예외마다 이벤트는 하나이고,
    # 응답의 trackingId 가 그 이벤트 ID 다.
    assert None not in tracking_ids
    assert [event["event_id"] for event in transport.events] == tracking_ids
