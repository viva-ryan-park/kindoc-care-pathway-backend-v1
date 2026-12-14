from enum import StrEnum


class LoginLockScope(StrEnum):
    """로그인 잠금 범위."""

    # 같은 이메일을 같은 IP 에서만 막는다. 시간이 지나면 풀린다.
    EMAIL_AND_IP = "EMAIL_AND_IP"
    # 같은 이메일을 어느 IP 에서든 막는다. 시간이 지나면 풀린다.
    EMAIL = "EMAIL"
    # 같은 이메일을 어느 IP 에서든 막는다. 관리자가 풀 때까지 이어진다.
    CONSECUTIVE_FAILURES = "CONSECUTIVE_FAILURES"
