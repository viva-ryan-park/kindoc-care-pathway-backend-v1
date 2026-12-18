"""AI 서버(이너핑크)가 부르는 콜백의 응답 모양.

AI 서버와 주고받는 것은 Pathway 규칙을 쓰지 않고 기존(adoc-backend)과 똑같이 한다 (2026-12-18 결정).
콜백 라우터는 route_class=InnerpinkCallbackRoute 로 만들고, 오류는 InnerpinkCallbackError 로 낸다.

- 오류 본문: 기존 미들웨어와 같은 {"status", "msg", "detail", "code"}
- 요청 검증 실패: 기존 FastAPI 기본과 같은 422 {"detail": [...]}
"""

from collections.abc import Callable, Coroutine
from typing import Any

from fastapi import Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute


class InnerpinkCallbackError(Exception):
    """콜백 오류. code 는 기존 errors 테이블의 코드다. msg 문구는 기존 DB 에만 있어 확인 필요."""

    status_code: int
    code: str
    msg: str

    def __init__(self, detail: str = "") -> None:
        super().__init__(f"{self.code} {detail}")
        self.detail = detail


class InnerpinkCallbackRoute(APIRoute):
    """콜백 오류와 요청 검증 실패를 기존 모양으로 응답한다.

    의존성(콜백 키 확인)과 요청 검증은 이 핸들러 안에서 돌므로 여기서 함께 잡는다.
    """

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()

        async def handle(request: Request) -> Response:
            try:
                return await handler(request)
            except RequestValidationError as error:
                return JSONResponse(
                    status_code=422, content={"detail": jsonable_encoder(error.errors())}
                )
            except InnerpinkCallbackError as error:
                return JSONResponse(
                    status_code=error.status_code,
                    content={
                        "status": error.status_code,
                        "msg": error.msg,
                        "detail": error.detail,
                        "code": error.code,
                    },
                )

        return handle
