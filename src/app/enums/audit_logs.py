from enum import StrEnum


class AuditActorType(StrEnum):
    """한 사람의 유형."""

    USER = "USER"
    ADMIN = "ADMIN"
    # 로그인 전 요청자 (로그인 실패·거절, 토큰 갱신 실패). 계정 주인인지 알 수 없다.
    ANONYMOUS = "ANONYMOUS"
    # 서버에서 실행한 명령
    SYSTEM = "SYSTEM"


class AuditAction(StrEnum):
    """한 일. 기능이 늘면 여기에 추가한다."""

    LOGIN_SUCCEEDED = "LOGIN_SUCCEEDED"
    # 없는 아이디이거나 비밀번호가 틀렸다.
    LOGIN_FAILED = "LOGIN_FAILED"
    # 비밀번호는 맞지만 사용 중지·중복 로그인으로 받지 않았다.
    # 또는 잠긴 동안 들어와 비밀번호를 보지 않고 받지 않았다.
    LOGIN_REJECTED = "LOGIN_REJECTED"
    # 로그인 실패가 쌓여 잠금이 걸렸다. 그 실패는 LOGIN_FAILED 로 따로 남는다.
    LOGIN_LOCKED = "LOGIN_LOCKED"
    # 계정 관리자가 로그인 잠금과 미사용 차단을 풀었다.
    # before_value 에 풀기 전 is_locked·is_inactive.
    LOGIN_UNLOCKED = "LOGIN_UNLOCKED"
    LOGOUT = "LOGOUT"
    # 토큰 갱신에 실패했다. 갱신 성공은 남기지 않는다.
    # 이름에 token 을 넣지 않는다 (Ruff S105 가 비밀값으로 오인).
    REFRESH_FAILED = "REFRESH_FAILED"
    ACCOUNT_CREATED = "ACCOUNT_CREATED"
    # 계정 관리자가 계정을 고쳤다 (사용 여부만 바꾼 것도). before_value·after_value 에 바뀐 칸만.
    # 바뀐 칸이 없으면 남기지 않는다.
    ACCOUNT_UPDATED = "ACCOUNT_UPDATED"
    # 본인이 비밀번호를 바꿨다. 실패는 CREDENTIAL_CHANGE_FAILED.
    # 이름에 password 를 넣지 않는다 (Ruff S105 가 비밀값으로 오인).
    CREDENTIAL_CHANGED = "CREDENTIAL_CHANGED"
    CREDENTIAL_CHANGE_FAILED = "CREDENTIAL_CHANGE_FAILED"
    # 본인이 2차 인증을 등록했다 (LG-03). 비밀값·번호는 남기지 않는다.
    TOTP_REGISTERED = "TOTP_REGISTERED"
    # 로그인 때 2차 인증 번호가 맞았다. LOGIN_SUCCEEDED 와 함께 남는다.
    TOTP_VERIFIED = "TOTP_VERIFIED"
    # 로그인 때 2차 인증 번호가 틀렸거나 이미 쓴 번호다. 로그인 실패로 센다.
    # 번호를 보내지 않은 첫 요청(TOTP_REQUIRED)은 남기지 않는다.
    TOTP_FAILED = "TOTP_FAILED"
    # 계정 관리자가 다른 계정의 2차 인증을 재설정했다 (LG-05). 그 계정의 로그인도 끝난다.
    # 등록하지 않은 계정이라 바뀐 것이 없으면 남기지 않는다.
    TOTP_RESET = "TOTP_RESET"
    # 계정 관리자가 다른 계정의 비밀번호를 초기화했다. 값은 남기지 않는다.
    CREDENTIAL_RESET = "CREDENTIAL_RESET"
    # after_value 에 저장한 칸 전부.
    CENTER_CREATED = "CENTER_CREATED"
    # before_value·after_value 에 바뀐 칸만. 바뀐 칸이 없으면 남기지 않는다.
    CENTER_UPDATED = "CENTER_UPDATED"
    # before_value 에 지우기 전 칸 전부.
    CENTER_DELETED = "CENTER_DELETED"
    # 센터 등록·수정 때 병원대분류가 새로 생겼다. after_value 에 이름.
    CENTER_GROUP_CREATED = "CENTER_GROUP_CREATED"
    # after_value 에 저장한 칸 전부.
    LARGE_CHECKUP_CREATED = "LARGE_CHECKUP_CREATED"
    # before_value·after_value 에 바뀐 칸만. 바뀐 칸이 없으면 남기지 않는다.
    LARGE_CHECKUP_UPDATED = "LARGE_CHECKUP_UPDATED"
    # after_value 에 저장한 칸 전부.
    MIDDLE_CHECKUP_CREATED = "MIDDLE_CHECKUP_CREATED"
    # before_value·after_value 에 바뀐 칸만. 바뀐 칸이 없으면 남기지 않는다.
    # 대분류를 옮기면 하위 소분류의 대분류도 함께 바뀌지만 소분류마다 따로 남기지 않는다.
    MIDDLE_CHECKUP_UPDATED = "MIDDLE_CHECKUP_UPDATED"
    # after_value 에 요청으로 받은 칸 전부 (받지 않는 칸은 모델 기본값이라 남기지 않는다).
    SMALL_CHECKUP_CREATED = "SMALL_CHECKUP_CREATED"
    # before_value·after_value 에 바뀐 칸만. 바뀐 칸이 없으면 남기지 않는다.
    SMALL_CHECKUP_UPDATED = "SMALL_CHECKUP_UPDATED"
    # 대상은 소분류(SMALL_CHECKUP). 기준 행 번호는 바꿀 때마다 새로 생기므로 소분류 번호로 남긴다.
    # before_value·after_value 에 바뀐 칸만. 처음 넣으면 after_value 에 11칸 전부.
    # 모두 지금 기준과 같으면 새 행도 기록도 남기지 않는다.
    SMALL_CHECKUP_CRITERIA_UPDATED = "SMALL_CHECKUP_CRITERIA_UPDATED"
    # 건강정보는 복사하지 않는다. 센터·검진 타입·검진일·결과 값 개수만 남긴다.
    CHECKUP_RESULT_CREATED = "CHECKUP_RESULT_CREATED"
    # 일괄 등록이 같은 결과를 덮어씀. 남기는 값은 CHECKUP_RESULT_CREATED 와 같다.
    CHECKUP_RESULT_UPDATED = "CHECKUP_RESULT_UPDATED"
    # 대상은 메모(CHECKUP_RESULT_MEMO). 메모 글은 건강정보가 들어갈 수 있어 남기지 않는다.
    # after_value 에 검진 결과 번호·작성 구분.
    CHECKUP_RESULT_MEMO_CREATED = "CHECKUP_RESULT_MEMO_CREATED"
    # before_value 에 검진 결과 번호·작성 구분. 메모 행은 지워지므로 이 기록만 남는다.
    CHECKUP_RESULT_MEMO_DELETED = "CHECKUP_RESULT_MEMO_DELETED"
    # 유소견 검사의 의료진 소견을 쓰거나 고치거나 지웠다. 대상은 검진 결과(CHECKUP_RESULT).
    # 소견 글은 건강정보라 남기지 않는다. before_value·after_value 에 소분류 코드와 소견이 있는지.
    # 바뀐 것이 없으면 남기지 않는다.
    EVALUATION_DOCTOR_NOTE_UPDATED = "EVALUATION_DOCTOR_NOTE_UPDATED"


class AuditTargetType(StrEnum):
    """대상 종류. 기능이 늘면 여기에 추가한다."""

    ACCOUNT = "ACCOUNT"
    CHECKUP_CENTER = "CHECKUP_CENTER"
    CENTER_GROUP = "CENTER_GROUP"
    LARGE_CHECKUP = "LARGE_CHECKUP"
    MIDDLE_CHECKUP = "MIDDLE_CHECKUP"
    SMALL_CHECKUP = "SMALL_CHECKUP"
    CHECKUP_RESULT = "CHECKUP_RESULT"
    CHECKUP_RESULT_MEMO = "CHECKUP_RESULT_MEMO"


class AuditReason(StrEnum):
    """시스템이 정하는 이유 코드. reason 칸에는 사람이 쓴 사유도 들어간다."""

    # LOGIN_SUCCEEDED: 이전 로그인을 끝내고 들어왔다 (is_force)
    NEW_LOGIN = "NEW_LOGIN"
    # LOGIN_FAILED
    UNKNOWN_EMAIL = "UNKNOWN_EMAIL"
    # 이름에 password 를 넣지 않는다 (Ruff S105 가 비밀값으로 오인).
    # CREDENTIAL_CHANGE_FAILED 도 현재 비밀번호가 틀리면 WRONG_CREDENTIAL 을 쓴다.
    WRONG_CREDENTIAL = "WRONG_CREDENTIAL"
    # LOGIN_REJECTED (REFRESH_FAILED 도 ACCOUNT_STOPPED·ACCOUNT_INACTIVE 를 쓴다)
    ACCOUNT_STOPPED = "ACCOUNT_STOPPED"
    # 오래 접속하지 않아 막혔다 (보안 점검표 AC-05)
    ACCOUNT_INACTIVE = "ACCOUNT_INACTIVE"
    DUPLICATE_SESSION = "DUPLICATE_SESSION"
    # LOGIN_REJECTED: 시간이 지나면 풀리는 잠금에 걸려 있다
    LOCKED = "LOCKED"
    # LOGIN_LOCKED: 걸린 잠금 범위.
    # LOGIN_REJECTED 도 관리자가 풀 때까지의 잠금이면 CONSECUTIVE_FAILURES 를 쓴다.
    EMAIL_AND_IP = "EMAIL_AND_IP"
    EMAIL = "EMAIL"
    CONSECUTIVE_FAILURES = "CONSECUTIVE_FAILURES"
    # REFRESH_FAILED
    SESSION_EXPIRED = "SESSION_EXPIRED"
    # 갱신 오류 코드 INVALID_TOKEN 과 짝이다.
    # 이름에 token 을 넣지 않는다 (Ruff S105 가 비밀값으로 오인).
    INVALID_SESSION = "INVALID_SESSION"
    SESSION_REPLACED = "SESSION_REPLACED"
    # ACCOUNT_CREATED: 서버에서 실행한 명령으로 만들었다
    SERVER_COMMAND = "SERVER_COMMAND"
    # CREDENTIAL_CHANGED: 비밀번호 변경이 필요한 계정이 바꿨다
    REQUIRED_CHANGE = "REQUIRED_CHANGE"
    # CREDENTIAL_CHANGE_FAILED: 새 비밀번호가 현재 또는 최근 비밀번호와 같다
    CREDENTIAL_REUSED = "CREDENTIAL_REUSED"
    # TOTP_FAILED: 번호가 틀렸다
    WRONG_TOTP_CODE = "WRONG_TOTP_CODE"
    # TOTP_FAILED: 같은 시간 구간의 번호를 이미 썼다
    TOTP_REUSED = "TOTP_REUSED"
