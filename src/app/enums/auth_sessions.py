from enum import StrEnum


class SessionRevokeReason(StrEnum):
    """로그인 세션을 끝낸 이유."""

    LOGOUT = "LOGOUT"
    # 이미 바꾼 이전 리프레시 토큰이 다시 들어왔다. 토큰이 새어 나간 것으로 보고 세션을 끝낸다.
    REUSE_DETECTED = "REUSE_DETECTED"
