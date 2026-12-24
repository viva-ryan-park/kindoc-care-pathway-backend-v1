"""앱 설정. 환경 변수와 .env 에서 읽는다 — 다른 곳에서 os.environ 을 직접 읽지 않는다."""

from datetime import time
from functools import lru_cache
from typing import Literal, Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.lib.encryption import is_valid_encryption_key
from app.lib.rsa_keys import normalize_pem, validate_rsa_private_key

type Environment = Literal["local", "dev", "qa", "prod", "test"]
type LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR"]


class Settings(BaseSettings):
    # 설정 오류에 입력 값을 싣지 않는다. 싣으면 시작 오류 로그에 키·비밀번호가 찍힌다.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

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
    # 2차 인증 비밀값을 DB 에 암호화해 넣는 키 (보안 준수 기준 LG-04). 기본값이 없어 빠지면
    # 앱이 뜨지 않는다. 키를 잃으면 모든 2차 인증을 다시 등록해야 한다.
    # 운영 키는 시크릿 저장소에 둔다.
    totp_encryption_key: SecretStr
    # OTP 앱에 보이는 서비스 이름
    totp_issuer: str = Field(default="Kindoc Care Pathway", min_length=1)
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

    # AI 서버(이너핑크). 키는 기본값을 두지 않는다. 값이 빠지면 앱이 시작할 때 실패한다.
    # 개발·QA·운영은 https 만 쓴다. 로컬·테스트만 더미 서버의 http 를 허용한다.
    innerpink_base_url: str = Field(min_length=1)
    # 보낼 때 Authorization 헤더에 그대로 싣는다.
    innerpink_api_key: SecretStr = Field(min_length=1)
    # AI 서버가 콜백에 x-adoc-api-key 로 싣는 키. 콜백 주소에서만 확인한다 (64자 이상).
    ai_callback_api_key: SecretStr = Field(min_length=64)
    # 큐 등록 본문의 현장 수검자 키(WALKIN#…)를 만드는 HMAC 키 (64자 이상).
    # 바꾸면 같은 사람의 키가 달라진다.
    ai_user_key_secret: SecretStr = Field(min_length=64)
    # 연결 3초·응답 10초. 연결 실패와 502·503·504 에만 다시 보낸다 (응답 지연은 다시 보내지 않음).
    innerpink_connect_timeout_seconds: float = Field(default=3, gt=0)
    innerpink_read_timeout_seconds: float = Field(default=10, gt=0)
    innerpink_retry_count: int = Field(default=2, ge=0)
    # 부위별 건강나이를 주는 AI 서버의 결과 화면 서버 주소.
    # 큐를 받는 서버와 주소가 다르고 키는 같다.
    # 개발·QA·운영은 필수, 로컬·테스트는 없으면 건강나이를 받지 않고 비워 둔다.
    innerpink_result_page_base_url: str | None = None
    # 추적관찰 보고서 미리보기(이너핑크 결과 페이지) 토큰을 서명하는 RSA 개인 키.
    # 이너핑크는 짝이 되는 공개 키로 확인한다. 기본값을 두지 않는다. 값이 빠지거나 RSA 개인 키가
    # 아니면 앱이 시작할 때 실패한다.
    innerpink_preview_jwt_private_key: SecretStr
    # 미리보기 토큰 유효 시간(초). 웹이 미리보기를 열 때마다 새로 받는다 (10초).
    innerpink_preview_token_seconds: int = Field(default=10, ge=1)

    # 포트원(V1) 휴대폰 본인인증 키. 수검자가 보고서를 열 때 본인인지 확인한다.
    # 개발·QA·운영은 필수. 로컬·테스트는 없으면 본인인증이 실패한다.
    portone_api_key: SecretStr | None = None
    portone_api_secret: SecretStr | None = None
    portone_connect_timeout_seconds: float = Field(default=3, gt=0)
    portone_read_timeout_seconds: float = Field(default=10, gt=0)
    # 로컬에서만 포트원 없이 본인인증을 확인한다. 기본은 꺼짐이고 개발·QA·운영에서 켜면 앱이
    # 시작하지 않는다. ENVIRONMENT 가 빠지면 local 로 뜨므로 따로 켜야만 동작하게 한다.
    examinee_local_verification_enabled: bool = False
    # 본인인증한 수검자가 보고서를 볼 수 있는 시간(초). 30분이고 연장하지 않는다.
    examinee_session_seconds: int = Field(default=1800, ge=1)

    # 메시지허브(LG U+) msg_hub DB 접속 주소. 개발·QA·운영은 필수, 로컬·테스트는 없으면
    # 알림톡을 메시지허브에 넣지 않고 건너뛴다. 비밀번호가 들어 있다.
    msghub_database_url: SecretStr | None = None
    # 알림톡 링크에 쓰는 착한의사 웹 주소. 개발·QA·운영은 필수.
    adoc_web_url: str | None = None
    # 유소견 안내 알림톡을 보내는 시각 (KST). 모든 환경에서 고른 날 + 이 시각이다
    # (운영 14:00).
    evaluation_alimtalk_send_time: time = time(14, 0)

    @field_validator("totp_encryption_key")
    @classmethod
    def _check_totp_encryption_key(cls, value: SecretStr) -> SecretStr:
        """모양이 틀린 키로 뜨면 첫 2차 인증 등록 때에야 실패한다. 시작할 때 막는다."""
        if not is_valid_encryption_key(value.get_secret_value()):
            msg = "TOTP_ENCRYPTION_KEY 는 Fernet 키여야 한다 (.env.example 의 키 만들기 명령 참고)"
            raise ValueError(msg)
        return value

    @property
    def msghub_url(self) -> str | None:
        """메시지허브 접속 주소 (없으면 None)."""
        if self.msghub_database_url is None:
            return None
        return self.msghub_database_url.get_secret_value()

    @model_validator(mode="after")
    def _require_msghub_outside_local(self) -> Self:
        """개발·QA·운영에서 메시지허브 접속 주소나 착한의사 웹 주소가 없으면 시작하지 않는다.

        설정 누락을 발송일이 아니라 배포할 때 알기 위해서다.
        """
        if self.environment in ("local", "test"):
            return self
        if self.msghub_database_url is None:
            raise ValueError("MSGHUB_DATABASE_URL 은 개발·QA·운영에서 필수다")
        if not self.adoc_web_url:
            raise ValueError("ADOC_WEB_URL 은 개발·QA·운영에서 필수다")
        return self

    @model_validator(mode="after")
    def _require_identity_verification_outside_local(self) -> Self:
        """개발·QA·운영에서 수검자 본인인증이 빠지거나 풀린 채로 시작하지 않는다."""
        if self.environment in ("local", "test"):
            return self
        if self.examinee_local_verification_enabled:
            raise ValueError("EXAMINEE_LOCAL_VERIFICATION_ENABLED 는 로컬에서만 켤 수 있다")
        for name, value in (
            ("PORTONE_API_KEY", self.portone_api_key),
            ("PORTONE_API_SECRET", self.portone_api_secret),
        ):
            # 빈 문자열도 없는 것으로 본다. SecretStr 은 비어 있으면 거짓이다
            if not value:
                raise ValueError(f"{name} 은 개발·QA·운영에서 필수다")
        return self

    @model_validator(mode="after")
    def _load_preview_private_key(self) -> Self:
        """미리보기 개인 키를 PEM 으로 바꿔 두고 RSA 개인 키인지 본다.

        세 형식(PEM, `\\n` 으로 적은 PEM, base64)을 받는다.
        """
        pem = normalize_pem(self.innerpink_preview_jwt_private_key.get_secret_value())
        try:
            validate_rsa_private_key(pem)
        except ValueError:
            raise ValueError(
                "INNERPINK_PREVIEW_JWT_PRIVATE_KEY 가 RSA 개인 키 PEM 이 아니다"
            ) from None
        self.innerpink_preview_jwt_private_key = SecretStr(pem)
        return self

    @model_validator(mode="after")
    def _require_https_outside_local(self) -> Self:
        """개발·QA·운영에서 AI 서버 주소가 https 가 아니면 시작하지 않는다.

        키와 검진 결과가 헤더·본문에 그대로 실리므로 http 로는 보내지 않는다.
        """
        if self.environment not in ("local", "test") and not self.innerpink_base_url.startswith(
            "https://"
        ):
            raise ValueError("INNERPINK_BASE_URL 은 개발·QA·운영에서 https:// 로 시작해야 한다")
        if self.environment not in ("local", "test") and not (
            self.innerpink_result_page_base_url or ""
        ).startswith("https://"):
            raise ValueError(
                "INNERPINK_RESULT_PAGE_BASE_URL 은 개발·QA·운영에서 필수고 "
                "https:// 로 시작해야 한다"
            )
        return self

    @property
    def docs_enabled(self) -> bool:
        """운영 환경에서는 API 문서(/docs, /redoc, /openapi.json)를 열지 않는다."""
        return self.environment != "prod"


@lru_cache
def get_settings() -> Settings:
    return Settings()
