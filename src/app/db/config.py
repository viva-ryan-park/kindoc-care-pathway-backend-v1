"""Tortoise ORM 설정. 앱(lifespan)과 마이그레이션 CLI 가 같은 설정을 쓴다.

CLI 는 pyproject.toml 의 [tool.tortoise] 로 이 모듈의 TORTOISE_ORM 을 찾는다.
"""

from typing import Any

from tortoise.backends.base.config_generator import expand_db_url

from app.core.config import get_settings

# 저장 기준은 UTC (규약 §9.1). DB 서버 설정과 상관없이 연결마다 세션 시간대를 맞춘다.
_SESSION_INIT_SQL = "SET time_zone = '+00:00'"


def build_tortoise_config(database_url: str) -> dict[str, Any]:
    connection = expand_db_url(database_url)
    connection["credentials"]["init_command"] = _SESSION_INIT_SQL
    return {
        "connections": {"default": connection},
        "apps": {
            "models": {
                "models": ["app.db.models"],
                "default_connection": "default",
                # 저장소 루트의 migrations/ 패키지
                "migrations": "migrations",
            },
        },
        "use_tz": True,
        "timezone": "UTC",
    }


def __getattr__(name: str) -> Any:
    """마이그레이션 CLI 가 `TORTOISE_ORM` 을 읽는 순간에 설정을 만든다 (PEP 562).

    모듈 변수로 바로 만들면 이 모듈을 import 하기만 해도 DATABASE_URL 이 있어야 한다.
    그러면 .env 가 없는 CI 에서 테스트가 import 단계에서 실패한다. 앱은 이 값을 쓰지 않고
    시작할 때 build_tortoise_config() 로 새로 만든다.
    """
    if name == "TORTOISE_ORM":
        return build_tortoise_config(get_settings().database_url)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
