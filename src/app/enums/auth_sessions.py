from enum import StrEnum


class SessionRevokeReason(StrEnum):
    """로그인 세션을 끝낸 이유."""

    LOGOUT = "LOGOUT"
    # 이미 바꾼 이전 리프레시 토큰이 다시 들어왔다. 토큰이 새어 나간 것으로 보고 세션을 끝낸다.
    REUSE_DETECTED = "REUSE_DETECTED"
    # 같은 계정이 다른 곳에서 새로 로그인했다 (한 계정은 한 세션만, 보안 준수 기준 SS-02).
    NEW_LOGIN = "NEW_LOGIN"
    # 비밀번호를 바꿨다. 그 계정의 세션을 모두 끝낸다 (PW-04).
    # 이름에 password 를 넣지 않는다 (Ruff S105 가 비밀값으로 오인).
    CREDENTIAL_CHANGED = "CREDENTIAL_CHANGED"


class LoginLockScope(StrEnum):
    """로그인 잠금 범위 (보안 준수 기준 LG-02)."""

    # 같은 아이디를 같은 IP 에서만 막는다.
    EMAIL_AND_IP = "EMAIL_AND_IP"
    # IP 와 관계없이 같은 아이디를 막는다.
    EMAIL = "EMAIL"
