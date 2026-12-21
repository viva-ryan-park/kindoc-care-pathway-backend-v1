"""메시지허브 요청 실패. 응답으로 나가지 않는다. 도메인 service 가 받아 자기 오류로 바꾼다."""


class MsgHubRequestError(Exception):
    """메시지허브 DB 에 쓰거나 읽지 못했다."""

    def __init__(self, action: str) -> None:
        super().__init__(f"메시지허브 {action} 실패")
        self.action = action
