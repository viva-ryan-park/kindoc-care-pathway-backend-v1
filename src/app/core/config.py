"""앱 설정. 환경 변수와 .env 에서 읽는다 — 다른 곳에서 os.environ 을 직접 읽지 않는다."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.lib.encryption import is_valid_encryption_key

type Environment = Literal["local", "dev", "qa", "prod", "test"]
type LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "kindoc-care-pathway-backend"
    api_version: str = "KindocCarePathwayApi/1"
    environment: Environment = "local"

    # 기본값을 두지 않는다. 배포 환경에서 값이 빠지면 앱이 조용히 localhost 로 붙지 않고
    # 시작할 때 바로 실패한다. 로컬은 .env 가 채운다.
    database_url: str

    log_level: LogLevel = "INFO"
    log_json: bool = False

    cors_origins: list[str] = []

    # 액세스 토큰 서명 키 (HMAC-SHA256, 32자 이상). 기본값을 두지 않는다.
    # 값이 빠지면 앱이 시작할 때 실패한다 (보안 준수 기준 SS-07).
    jwt_secret: SecretStr = Field(min_length=32)
    # 2차 인증 비밀값을 DB 에 암호화해 넣는 키 (LG-04). 기본값이 없어 빠지면 앱이 뜨지 않는다.
    # 키를 잃으면 모든 2차 인증을 다시 등록해야 한다. 운영 키는 시크릿 저장소에 둔다.
    totp_encryption_key: SecretStr
    # OTP 앱에 보이는 서비스 이름
    totp_issuer: str = "Kindoc Care Pathway"
    # 아래 시간은 보안 운영기준 잠정값이다 (보안 준수 기준 §3). 승인되면 값만 바꾼다.
    access_token_minutes: int = Field(default=60, ge=1)
    session_hours: int = Field(default=3, ge=1)
    # 로그인 실패 잠금 (LG-02). 같은 아이디·같은 IP: window 분 안에 count 번 틀리면 minutes 분 잠금.
    login_lock_ip_failure_count: int = Field(default=5, ge=1)
    login_lock_ip_window_minutes: int = Field(default=10, ge=1)
    login_lock_ip_minutes: int = Field(default=10, ge=1)
    # 같은 아이디 (IP 무관)
    login_lock_email_failure_count: int = Field(default=10, ge=1)
    login_lock_email_window_minutes: int = Field(default=30, ge=1)
    login_lock_email_minutes: int = Field(default=30, ge=1)
    # 다시 쓰지 못하는 최근 비밀번호 개수. 지금 비밀번호를 포함한다
    # (PW-03, 보안 준수 기준 §3 잠정값).
    password_history_count: int = Field(default=3, ge=1)
    # 이 기간(일) 동안 로그인하지 않은 계정은 로그인을 막는다 (AC-05, 보안 준수 기준 §3 잠정값).
    account_inactive_days: int = Field(default=90, ge=1)
    # 리프레시 토큰 쿠키의 Secure 속성. http 인 로컬 개발에서만 false 로 둔다.
    refresh_cookie_secure: bool = True

    @field_validator("totp_encryption_key")
    @classmethod
    def _check_totp_encryption_key(cls, value: SecretStr) -> SecretStr:
        # 모양이 틀린 키로 뜨면 첫 2차 인증 등록 때에야 실패한다. 시작할 때 막는다.
        if not is_valid_encryption_key(value.get_secret_value()):
            msg = "TOTP_ENCRYPTION_KEY 는 Fernet 키여야 한다 (.env.example 의 키 만들기 명령 참고)"
            raise ValueError(msg)
        return value

    @property
    def docs_enabled(self) -> bool:
        """운영 환경에서는 API 문서(/docs, /redoc, /openapi.json)를 열지 않는다."""
        return self.environment != "prod"


@lru_cache
def get_settings() -> Settings:
    return Settings()
