"""앱 설정. 환경 변수와 .env 에서 읽는다 — 다른 곳에서 os.environ 을 직접 읽지 않는다."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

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
    # 리프레시 토큰 쿠키의 Secure 속성. http 인 로컬 개발에서만 false 로 둔다.
    refresh_cookie_secure: bool = True

    @property
    def docs_enabled(self) -> bool:
        """운영 환경에서는 API 문서(/docs, /redoc, /openapi.json)를 열지 않는다."""
        return self.environment != "prod"


@lru_cache
def get_settings() -> Settings:
    return Settings()
