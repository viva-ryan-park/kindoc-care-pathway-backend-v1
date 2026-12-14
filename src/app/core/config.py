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

    # 토큰 서명 키 (64자 이상). 기본값을 두지 않는다. 값이 빠지면 앱이 시작할 때 실패한다.
    # HS512 는 키가 해시 길이(64바이트) 이상이어야 한다 (RFC 7518 3.2).
    jwt_secret: SecretStr = Field(min_length=64)
    # 토큰 유효 시간(초). 로그인 때는 액세스·리프레시 토큰 모두 1시간,
    # 토큰을 갱신할 때는 액세스·리프레시 토큰 모두 3시간이다.
    login_token_seconds: int = Field(default=3600, ge=1)
    refreshed_access_token_seconds: int = Field(default=10800, ge=1)
    refreshed_refresh_token_seconds: int = Field(default=10800, ge=1)
    # 로그인 잠금 (보안 준수 기준 LG-02, 값은 같은 문서 §3 의 잠정값).
    # 같은 IP 에서 10분 안에 5번 실패하면 그 IP 에서 10분 잠근다.
    login_lock_ip_fail_limit: int = Field(default=5, ge=1)
    login_lock_ip_window_seconds: int = Field(default=600, ge=1)
    login_lock_ip_lock_seconds: int = Field(default=600, ge=1)
    # IP 와 상관없이 30분 안에 10번 실패하면 어디서든 30분 잠근다.
    login_lock_email_fail_limit: int = Field(default=10, ge=1)
    login_lock_email_window_seconds: int = Field(default=1800, ge=1)
    login_lock_email_lock_seconds: int = Field(default=1800, ge=1)
    # 비밀번호를 맞히지 않고 20번 실패하면 관리자가 풀 때까지 잠근다.
    login_lock_consecutive_fail_limit: int = Field(default=20, ge=1)
    # 실패 기록을 남겨 두는 날수. 연속 실패는 이 안에서만 센다. 위 두 시간 창보다 길어야 한다.
    login_failure_retention_days: int = Field(default=30, ge=1)
    # 다시 쓰지 못하는 비밀번호 개수. 현재 비밀번호를 포함해 최근 3개 (보안 준수 기준 PW-03).
    password_history_count: int = Field(default=3, ge=1)
    # 이 날수보다 오래 접속하지 않은 계정은 로그인·토큰 갱신을 막는다 (보안 준수 기준 AC-05).
    account_inactive_days: int = Field(default=90, ge=1)
    # 리프레시 토큰 쿠키에 Secure 를 붙인다.
    # 로컬은 http 라 Secure 쿠키가 저장되지 않아 로컬에서만 끈다.
    refresh_cookie_secure: bool = True

    @property
    def docs_enabled(self) -> bool:
        """운영 환경에서는 API 문서(/docs, /redoc, /openapi.json)를 열지 않는다."""
        return self.environment != "prod"


@lru_cache
def get_settings() -> Settings:
    return Settings()
