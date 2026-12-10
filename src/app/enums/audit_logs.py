from enum import StrEnum


class AuditEvent(StrEnum):
    """감사 기록 사건 (보안 준수 기준 AU-01). 기능이 늘면 여기에 추가한다."""

    LOGIN_SUCCEEDED = "LOGIN_SUCCEEDED"
    # 아이디나 비밀번호가 틀렸다.
    LOGIN_FAILED = "LOGIN_FAILED"
    # 실패가 반복되어 잠금이 걸렸다.
    LOGIN_LOCKED = "LOGIN_LOCKED"
    # 잠김·중지·중복 로그인으로 로그인을 받지 않았다.
    LOGIN_REJECTED = "LOGIN_REJECTED"
    LOGOUT = "LOGOUT"
    SESSION_EXTENDED = "SESSION_EXTENDED"
    # 토큰 갱신이나 로그인 연장에 실패했다.
    # 이름에 token 을 넣지 않는다 (Ruff S105 가 비밀값으로 오인).
    REFRESH_FAILED = "REFRESH_FAILED"
    ACCOUNT_CREATED = "ACCOUNT_CREATED"
    # 본인이 2차 인증을 등록했다 (LG-03).
    TOTP_REGISTERED = "TOTP_REGISTERED"
    # 로그인에서 2차 인증 번호를 확인했다. 로그인 성공과 함께 남는다.
    TOTP_VERIFIED = "TOTP_VERIFIED"
    # 로그인에서 2차 인증 번호가 틀렸거나 이미 쓴 번호였다. 로그인 실패로 센다.
    TOTP_FAILED = "TOTP_FAILED"
    # 본인이 비밀번호를 바꿨다 / 바꾸지 못했다 (PW-04).
    # 이름에 password 를 넣지 않는다 (Ruff S105 가 비밀값으로 오인).
    CREDENTIAL_CHANGED = "CREDENTIAL_CHANGED"
    CREDENTIAL_CHANGE_FAILED = "CREDENTIAL_CHANGE_FAILED"


class AuditReason(StrEnum):
    """사건의 이유. 내부 기록에만 남기고 응답에는 내보내지 않는다."""

    # LOGIN_SUCCEEDED: 이전 로그인을 끝내고 들어왔다
    NEW_LOGIN = "NEW_LOGIN"
    # LOGIN_FAILED: 있는 아이디의 비밀번호가 틀렸다
    # 이름에 password 를 넣지 않는다 (Ruff S105 가 비밀값으로 오인).
    WRONG_CREDENTIAL = "WRONG_CREDENTIAL"
    UNKNOWN_EMAIL = "UNKNOWN_EMAIL"
    # LOGIN_LOCKED: 잠금 범위
    EMAIL_AND_IP = "EMAIL_AND_IP"
    EMAIL = "EMAIL"
    # LOGIN_REJECTED
    LOCKED = "LOCKED"
    ACCOUNT_STOPPED = "ACCOUNT_STOPPED"
    # 오래 로그인하지 않아 막혔다 (AC-05)
    ACCOUNT_INACTIVE = "ACCOUNT_INACTIVE"
    DUPLICATE_SESSION = "DUPLICATE_SESSION"
    # REFRESH_FAILED (ACCOUNT_STOPPED 도 쓴다)
    SESSION_EXPIRED = "SESSION_EXPIRED"
    REUSE_DETECTED = "REUSE_DETECTED"
    SESSION_REPLACED = "SESSION_REPLACED"
    # TOTP_FAILED: 번호가 틀렸다 / 이미 쓴 시간 구간의 번호다
    WRONG_TOTP_CODE = "WRONG_TOTP_CODE"
    TOTP_REUSED = "TOTP_REUSED"
    # CREDENTIAL_CHANGE_FAILED: 현재 비밀번호가 틀렸다(WRONG_CREDENTIAL), 잠겨 있다(LOCKED),
    # 새 비밀번호가 작성 규칙에 맞지 않다 / 최근에 쓴 것이다
    POLICY_VIOLATED = "POLICY_VIOLATED"
    RECENTLY_USED = "RECENTLY_USED"
    # ACCOUNT_CREATED: 서버에서 실행한 명령으로 만들었다 (행위자 계정 없음)
    SERVER_COMMAND = "SERVER_COMMAND"
