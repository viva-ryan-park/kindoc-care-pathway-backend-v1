"""포트원 요청 실패. 응답으로 나가지 않는다. 도메인 service 가 받아 도메인 예외로 바꾼다."""


class PortoneRequestError(Exception):
    """본인인증 결과를 받지 못했다.

    키가 없음, 연결 실패, 2xx 가 아닌 응답, 인증하지 않은 번호, 필요한 값이 빠진 응답.
    """

    def __init__(self, status_code: int | None) -> None:
        super().__init__(f"포트원 요청 실패 (status={status_code})")
        self.status_code = status_code
