"""요청 범위 값. RequestContextMiddleware 가 요청마다 채운다."""

from contextvars import ContextVar

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)
client_ip_var: ContextVar[str | None] = ContextVar("client_ip", default=None)


def get_request_id() -> str | None:
    """지금 처리 중인 요청의 ID. 요청 밖(배치, 시작 시점)에서는 None."""
    return request_id_var.get()


def get_client_ip() -> str | None:
    """지금 처리 중인 요청을 보낸 곳의 IP. 요청 밖이거나 알 수 없으면 None."""
    return client_ip_var.get()
