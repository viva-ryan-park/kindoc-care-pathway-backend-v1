"""예외 계층과 예외 핸들러 (규약 §5, ADR 0005).

service 는 이 계층의 예외를 던지고, 아래 핸들러가 모두 `ApiResponse` 에러 모양으로 바꾼다.
router 안에서 try/except 하거나 HTTPException 을 쓰지 않는다.
"""

from collections.abc import Mapping
from http import HTTPStatus
from typing import Any, ClassVar

import sentry_sdk
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from loguru import logger
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.context import get_request_id
from app.core.responses import ErrorBody, fail

REQUEST_ID_HEADER = "X-Request-ID"
_SERVER_ERROR_MESSAGE = "일시적인 오류가 발생했습니다. 문제가 계속되면 고객센터로 문의해 주세요."


class ApiError(Exception):
    """모든 앱 예외의 부모. 직접 raise 하지 않는다."""

    status_code: ClassVar[int] = HTTPStatus.INTERNAL_SERVER_ERROR
    code: ClassVar[str] = "INTERNAL_SERVER_ERROR"
    message: str = "오류가 발생했습니다."

    def __init__(
        self, message: str | None = None, *, details: list[dict[str, Any]] | None = None
    ) -> None:
        self.message = message or type(self).message
        self.details = details
        super().__init__(self.message)


class RequestError(ApiError):
    """클라이언트 요청 오류 (4xx)."""


class BadRequestError(RequestError):
    status_code = HTTPStatus.BAD_REQUEST
    code = "BAD_REQUEST"
    message = "필수 항목 누락 또는 숫자나 문자만 입력 가능한 항목인지 확인해 주세요."


class UnauthorizedError(RequestError):
    status_code = HTTPStatus.UNAUTHORIZED
    code = "UNAUTHORIZED"
    message = "로그인이 필요합니다."


class ForbiddenError(RequestError):
    status_code = HTTPStatus.FORBIDDEN
    code = "FORBIDDEN"
    message = "권한이 필요합니다."


class NotFoundError(RequestError):
    status_code = HTTPStatus.NOT_FOUND
    code = "NOT_FOUND"
    message = "요청한 리소스를 찾을 수 없습니다."


class MethodNotAllowedError(RequestError):
    status_code = HTTPStatus.METHOD_NOT_ALLOWED
    code = "METHOD_NOT_ALLOWED"
    message = "허용되지 않은 요청 방식입니다."


class ConflictError(RequestError):
    status_code = HTTPStatus.CONFLICT
    code = "CONFLICT"
    message = "이미 존재하거나 다른 요청과 충돌했습니다."


class BusinessRuleError(RequestError):
    """입력은 올바르지만 규칙상 처리할 수 없음 (기간 만료, 상태 전이 불가 등)."""

    status_code = HTTPStatus.UNPROCESSABLE_ENTITY
    code = "BUSINESS_RULE_VIOLATED"
    message = "요청을 처리할 수 없는 상태입니다."


class ServerError(ApiError):
    """서버 오류 (5xx)."""


class InternalServerError(ServerError):
    status_code = HTTPStatus.INTERNAL_SERVER_ERROR
    code = "INTERNAL_SERVER_ERROR"
    message = _SERVER_ERROR_MESSAGE


class BadGatewayError(ServerError):
    status_code = HTTPStatus.BAD_GATEWAY
    code = "BAD_GATEWAY"
    message = _SERVER_ERROR_MESSAGE


class GatewayTimeoutError(ServerError):
    status_code = HTTPStatus.GATEWAY_TIMEOUT
    code = "GATEWAY_TIMEOUT"
    message = _SERVER_ERROR_MESSAGE


VALIDATION_ERROR_CODE = "VALIDATION_ERROR"

# 라우터가 직접 만드는 HTTP 오류(없는 경로, 지원하지 않는 메서드)를 같은 계층으로 바꾼다.
_HTTP_STATUS_ERRORS: dict[int, type[ApiError]] = {
    HTTPStatus.NOT_FOUND: NotFoundError,
    HTTPStatus.METHOD_NOT_ALLOWED: MethodNotAllowedError,
}


def register_exception_handlers(app: FastAPI) -> None:
    """예상한 예외의 핸들러를 등록한다.

    처리하지 못한 예외(Exception)는 여기서 등록하지 않는다. FastAPI 의 Exception 핸들러는
    미들웨어 바깥에서 돌고, 응답을 보낸 뒤에도 예외를 서버로 다시 던져 로그가 두 번 남는다.
    대신 RequestContextMiddleware 가 잡아 `unexpected_error_response()` 로 응답한다.
    """
    app.add_exception_handler(ApiError, _handle_api_error)  # type: ignore[arg-type]
    app.add_exception_handler(RequestValidationError, _handle_validation_error)  # type: ignore[arg-type]
    app.add_exception_handler(StarletteHTTPException, _handle_http_exception)  # type: ignore[arg-type]


def unexpected_error_response(error: Exception) -> JSONResponse:
    """처리하지 못한 예외의 500 응답. 응답에는 일반 문구만 보낸다."""
    tracking_id = _report_server_error(error, "unhandled_exception")
    body = ErrorBody(
        code=InternalServerError.code, message=InternalServerError.message, tracking_id=tracking_id
    )
    return _error_response(HTTPStatus.INTERNAL_SERVER_ERROR, body)


async def _handle_api_error(_request: Request, error: ApiError) -> JSONResponse:
    tracking_id = None
    if isinstance(error, ServerError):
        tracking_id = _report_server_error(error, "server_error", code=error.code)
    body = ErrorBody(
        code=error.code, message=error.message, tracking_id=tracking_id, details=error.details
    )
    return _error_response(error.status_code, body)


async def _handle_validation_error(
    _request: Request, error: RequestValidationError
) -> JSONResponse:
    # 요청 값(input)은 응답에 되돌려 보내지 않는다 — 위치, 메시지, 종류만.
    details = [
        {"loc": list(item["loc"]), "msg": item["msg"], "type": item["type"]}
        for item in error.errors()
    ]
    body = ErrorBody(code=VALIDATION_ERROR_CODE, message=BadRequestError.message, details=details)
    return _error_response(HTTPStatus.BAD_REQUEST, body)


async def _handle_http_exception(_request: Request, error: StarletteHTTPException) -> JSONResponse:
    error_class = _HTTP_STATUS_ERRORS.get(error.status_code)
    if error_class is None:
        body = ErrorBody(code=f"HTTP_{error.status_code}", message=str(error.detail))
    else:
        body = ErrorBody(code=error_class.code, message=error_class.message)
    return _error_response(error.status_code, body, headers=error.headers)


def _report_server_error(error: Exception, event: str, **fields: Any) -> str | None:
    """5xx 예외를 Sentry 와 로그에 남기고 Sentry 이벤트 ID(trackingId)를 돌려준다.

    sentry-sdk 는 같은 예외를 한 번만 보낸다 (두 번째부터는 중복으로 버리고 None 을 준다).
    - loguru 의 ERROR 로그도 이벤트로 보내므로(LoguruIntegration) Sentry 를 로그보다 먼저 부른다.
    - status_code 가 5xx 인 예외(ServerError)는 Starlette 연동이 핸들러보다 먼저 보낸다.
      그때는 이 요청에서 마지막으로 보낸 이벤트 ID 를 쓴다.
    """
    tracking_id = None
    if sentry_sdk.is_initialized():
        tracking_id = sentry_sdk.capture_exception(error) or sentry_sdk.last_event_id()
    logger.opt(exception=error).error(event, tracking_id=tracking_id, **fields)
    return tracking_id


def _error_response(
    status_code: int,
    body: ErrorBody,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    content = fail(body, request_id=get_request_id() or "").model_dump(mode="json")
    return JSONResponse(status_code=status_code, content=content, headers=headers)
