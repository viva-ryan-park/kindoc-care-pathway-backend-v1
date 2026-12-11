"""요청 ID 와 접근 로그 미들웨어.

- 요청의 X-Request-ID 를 받아 쓰고, 없거나 형식이 이상하면 새로 만든다. 응답 헤더로 돌려준다.
- 요청을 보낸 곳의 IP 를 정한다 (lib/client_ip.py). 로그인 기록 등은 get_client_ip() 로 읽는다.
- 요청 처리 중 남긴 모든 로그에 request_id, method, path 를 붙인다.
- 요청마다 접근 로그 한 줄(http_request: status, duration_ms)을 남긴다.
  헬스 체크(/health)는 몇 초마다 호출되므로 성공한 요청은 남기지 않는다.
- 처리하지 못한 예외를 잡아 500 응답을 보낸다.
  이유는 core/exceptions.py 의 register_exception_handlers 를 본다.

BaseHTTPMiddleware 대신 순수 ASGI 로 작성한다.
컨텍스트 변수가 엔드포인트까지 그대로 전달되고 오버헤드가 작다.
"""

import re
import time
import uuid
from http import HTTPStatus

from loguru import logger
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.context import client_ip_var, request_id_var
from app.core.exceptions import REQUEST_ID_HEADER, unexpected_error_response
from app.lib.client_ip import resolve_client_ip

# 로그에 그대로 찍히는 값이라, 받아 쓰는 요청 ID 는 짧은 안전한 문자만 허용한다.
_VALID_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_MILLISECONDS_PER_SECOND = 1000
# 성공했을 때 접근 로그를 남기지 않는 경로 (헬스 체크).
_QUIET_PATHS = frozenset({"/health"})
_FORWARDED_FOR_HEADER = "x-forwarded-for"


class RequestContextMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        request_id = _resolve_request_id(headers.get(REQUEST_ID_HEADER))
        peer = scope.get("client")
        client_ip = resolve_client_ip(headers.get(_FORWARDED_FOR_HEADER), peer[0] if peer else None)
        status_code: int | None = None  # None 이면 아직 응답을 시작하지 않았다

        async def send_with_request_id(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message["status"])
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = request_id
            await send(message)

        token = request_id_var.set(request_id)
        client_ip_token = client_ip_var.set(client_ip)
        started_at = time.perf_counter()
        with logger.contextualize(
            request_id=request_id, method=scope["method"], path=scope["path"]
        ):
            try:
                await self.app(scope, receive, send_with_request_id)
            except Exception as error:
                # 응답을 이미 보내기 시작했다면 고칠 수 없다. 서버에 맡긴다.
                if status_code is not None:
                    raise
                response = unexpected_error_response(error)
                await response(scope, receive, send_with_request_id)
            finally:
                if not (scope["path"] in _QUIET_PATHS and _is_success(status_code)):
                    duration_ms = round(
                        (time.perf_counter() - started_at) * _MILLISECONDS_PER_SECOND, 1
                    )
                    logger.info("http_request", status=status_code, duration_ms=duration_ms)
                client_ip_var.reset(client_ip_token)
                request_id_var.reset(token)


def _resolve_request_id(received: str | None) -> str:
    if received is not None and _VALID_REQUEST_ID.match(received):
        return received
    return uuid.uuid4().hex


def _is_success(status_code: int | None) -> bool:
    return status_code is not None and status_code < HTTPStatus.BAD_REQUEST
