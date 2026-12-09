"""앱 설정. 환경 변수와 .env 에서 읽는다 — 다른 곳에서 os.environ 을 직접 읽지 않는다."""

from functools import lru_cache
from typing import Literal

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
    sentry_dsn: str | None = None

    @property
    def docs_enabled(self) -> bool:
        """운영 환경에서는 API 문서(/docs, /redoc, /openapi.json)를 열지 않는다."""
        return self.environment != "prod"


@lru_cache
def get_settings() -> Settings:
    return Settings()
