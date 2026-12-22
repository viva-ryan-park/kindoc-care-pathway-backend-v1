from dataclasses import dataclass

from pydantic import EmailStr, Field, field_validator

from app.core.schemas import KstDatetime, RequestSchema, Schema
from app.enums.accounts import AccountRole
from app.lib.passwords import RULE_DESCRIPTION, is_valid_password

# 계정 테이블의 이메일 칸 길이와 같다.
_EMAIL_MAX_LENGTH = 255
# 2차 인증 비밀값(base32, 160비트)과 번호(6자리)의 모양 (lib/totp.py).
_BASE32_160_BIT_PATTERN = r"^[A-Z2-7]{32}$"
_TOTP_CODE_PATTERN = r"^[0-9]{6}$"
_TOTP_SETUP_REQUIRED_DESCRIPTION = (
    "2차 인증 등록 필요 여부. 관리자가 등록하지 않았으면 참이고, 등록하기 전까지 "
    "2차 인증 등록·비밀번호 변경·로그아웃·내 정보 말고는 403 TOTP_SETUP_REQUIRED 를 받는다. "
    "비밀번호 변경이 먼저다"
)


class LoginRequest(RequestSchema):
    # EmailStr 는 앞뒤 공백을 지우고 @ 뒤 도메인을 소문자로 바꾼다. @ 앞은 입력한 그대로 둔다.
    email: EmailStr = Field(max_length=_EMAIL_MAX_LENGTH, description="로그인 아이디 (이메일)")
    password: str = Field(description="비밀번호")
    is_force: bool = Field(
        default=False,
        description="참이면 이미 로그인된 곳이 있어도 로그인하고, 그 로그인은 끝난다. "
        "처음에는 거짓으로 보내고, DUPLICATE_SESSION 을 받은 뒤 "
        "사용자가 확인하면 참으로 다시 보낸다",
    )
    totp_code: str | None = Field(
        default=None,
        pattern=_TOTP_CODE_PATTERN,
        description="2차 인증 번호 (6자리). 처음에는 보내지 않고, "
        "TOTP_REQUIRED 를 받은 뒤 넣어 다시 보낸다",
    )


class PasswordChangeRequest(RequestSchema):
    current_password: str = Field(description="현재 비밀번호")
    new_password: str = Field(
        description="새 비밀번호. 8~64자, 영문·숫자·특수문자 각 하나 이상. "
        "현재 비밀번호와 최근에 쓴 비밀번호는 쓸 수 없다"
    )

    @field_validator("new_password")
    @classmethod
    def _check_password_rule(cls, value: str) -> str:
        if not is_valid_password(value):
            raise ValueError(RULE_DESCRIPTION)
        return value


class LoginResponse(Schema):
    """리프레시 토큰은 본문에 넣지 않고 HttpOnly 쿠키로만 보낸다."""

    access_token: str = Field(description="액세스 토큰. Authorization: Bearer 헤더로 보낸다")
    access_token_expires_at: KstDatetime = Field(description="액세스 토큰이 끝나는 시각")
    refresh_token_expires_at: KstDatetime = Field(
        description="리프레시 토큰이 끝나는 시각. 이 시각이 지나면 다시 로그인해야 한다"
    )
    name: str = Field(description="이름")
    account_role: AccountRole = Field(description="계정 롤")
    is_password_change_required: bool = Field(
        description="비밀번호 변경 필요 여부. 참이면 바꾸기 전까지 비밀번호 변경·로그아웃·"
        "내 정보 말고는 403 PASSWORD_CHANGE_REQUIRED 를 받는다"
    )
    is_totp_setup_required: bool = Field(description=_TOTP_SETUP_REQUIRED_DESCRIPTION)


class TotpSetupResponse(Schema):
    """등록할 때 한 번만 보여 준다. 서버는 이 값을 저장하지 않는다 (LG-04)."""

    secret: str = Field(description="2차 인증 비밀값. QR 코드를 찍지 못할 때 앱에 직접 입력한다")
    otpauth_uri: str = Field(
        description="OTP 앱 등록 주소 (otpauth://). 화면은 이 값으로 QR 코드를 그린다"
    )


class TotpConfirmRequest(RequestSchema):
    secret: str = Field(
        pattern=_BASE32_160_BIT_PATTERN, description="2차 인증 등록 준비에서 받은 비밀값 그대로"
    )
    code: str = Field(pattern=_TOTP_CODE_PATTERN, description="OTP 앱에 표시된 6자리 번호")


class TokenRefreshResponse(Schema):
    """리프레시 토큰은 본문에 넣지 않고 HttpOnly 쿠키로만 보낸다."""

    access_token: str = Field(description="새 액세스 토큰. Authorization: Bearer 헤더로 보낸다")
    access_token_expires_at: KstDatetime = Field(description="새 액세스 토큰이 끝나는 시각")
    refresh_token_expires_at: KstDatetime = Field(
        description="새 리프레시 토큰이 끝나는 시각. 이 시각이 지나면 다시 로그인해야 한다"
    )


class CurrentAccount(Schema):
    """로그인한 계정. 로그인이 필요한 API 가 get_current_account 로 받는다."""

    id: int = Field(description="계정 번호")
    user_key: str = Field(description="계정 키 (UUID)")
    name: str = Field(description="이름")
    account_role: AccountRole = Field(description="계정 롤")
    center_id: int | None = Field(description="소속 센터 번호 (병원 담당자)")
    is_account_manager: bool = Field(description="계정 관리 권한")
    is_password_change_required: bool = Field(
        description="비밀번호 변경 필요 여부. 참이면 바꾸기 전까지 다른 기능을 쓸 수 없다"
    )
    is_totp_registered: bool = Field(description="2차 인증을 등록했는지")
    is_totp_setup_required: bool = Field(description=_TOTP_SETUP_REQUIRED_DESCRIPTION)


@dataclass(frozen=True)
class ClientInfo:
    """router → service 전달용. 요청을 보낸 곳."""

    ip_address: str | None
    user_agent: str | None


@dataclass(frozen=True)
class LoginResult:
    """service → router 전달용. 리프레시 토큰 원문은 쿠키에 넣을 때만 쓴다."""

    response: LoginResponse
    refresh_token: str
    # 쿠키가 브라우저에 남는 시간(초). 리프레시 토큰이 끝나는 시각까지.
    refresh_cookie_max_age: int


@dataclass(frozen=True)
class TokenRefreshResult:
    """service → router 전달용. 리프레시 토큰 원문은 쿠키에 넣을 때만 쓴다."""

    response: TokenRefreshResponse
    refresh_token: str
    # 쿠키가 브라우저에 남는 시간(초). 리프레시 토큰이 끝나는 시각까지.
    refresh_cookie_max_age: int
