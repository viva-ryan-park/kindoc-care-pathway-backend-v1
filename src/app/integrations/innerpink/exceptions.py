"""AI 서버(이너핑크) 요청 실패. 응답으로 나가지 않는다. 도메인 service 가 받아 상태를 바꾼다."""


class InnerpinkRequestError(Exception):
    """보내지 못했거나 2xx 가 아닌 응답을 받았다. 다시 보내기까지 끝난 뒤의 결과다."""

    def __init__(self, kind: str, status_code: int | None, *, is_unaccepted: bool = False) -> None:
        super().__init__(f"{kind} 요청 실패 (status={status_code})")
        self.kind = kind
        self.status_code = status_code
        # AI 서버가 요청을 받지 않은 것이 확실한지. 받았을 수 있으면 False 다
        self.is_unaccepted = is_unaccepted


class InnerpinkNotFoundError(InnerpinkRequestError):
    """AI 서버에 그 검진 결과가 없다 (404). 도메인은 큐 등록으로 다시 보낸다."""
