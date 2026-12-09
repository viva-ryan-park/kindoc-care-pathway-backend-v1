from enum import StrEnum


class SessionRevokeReason(StrEnum):
    """로그인 세션을 끝낸 이유."""

    LOGOUT = "LOGOUT"
    # 이미 바꾼 이전 리프레시 토큰이 다시 들어왔다. 토큰이 새어 나간 것으로 보고 세션을 끝낸다.
    REUSE_DETECTED = "REUSE_DETECTED"
    # 같은 계정이 다른 곳에서 새로 로그인했다 (한 계정은 한 세션만, 보안 준수 기준 SS-02).
    NEW_LOGIN = "NEW_LOGIN"
