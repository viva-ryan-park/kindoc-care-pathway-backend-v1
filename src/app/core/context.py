"""요청 범위 값. RequestContextMiddleware 가 요청마다 채운다."""

from contextvars import ContextVar

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)


def get_request_id() -> str | None:
    """지금 처리 중인 요청의 ID. 요청 밖(배치, 시작 시점)에서는 None."""
    return request_id_var.get()
