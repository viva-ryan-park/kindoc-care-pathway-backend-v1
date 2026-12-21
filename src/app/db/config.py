"""Tortoise ORM 설정. 앱(lifespan)과 마이그레이션 CLI 가 같은 설정을 쓴다.

CLI 는 pyproject.toml 의 [tool.tortoise] 로 이 모듈의 TORTOISE_ORM 을 찾는다.
"""

from typing import Any

from tortoise.backends.base.config_generator import expand_db_url

from app.core.config import get_settings

# 저장 기준은 UTC (규약 §9.1). DB 서버 설정과 상관없이 연결마다 세션 시간대를 맞춘다.
_SESSION_INIT_SQL = "SET time_zone = '+00:00'"


# 우리 DB 연결 이름. 연결이 둘 이상이라 트랜잭션은 이 이름을 준다 (기존과 같음, 규약 §9)
DEFAULT_CONNECTION = "default"
# 메시지허브(LG U+) msg_hub DB 의 연결·앱 이름
MSGHUB_CONNECTION = "msghub"


def build_tortoise_config(
    database_url: str, msghub_database_url: str | None = None
) -> dict[str, Any]:
    """우리 DB 연결과, 접속 정보가 있으면 메시지허브 연결을 만든다.

    메시지허브 앱에는 migrations 를 주지 않는다. 우리 테이블이 아니라 마이그레이션이 건드리지
    않는다. 세션 시간대도 바꾸지 않는다 (기존과 같음). 시각은 UTC 로 넣는다.
    """
    connection = expand_db_url(database_url)
    connection["credentials"]["init_command"] = _SESSION_INIT_SQL
    config: dict[str, Any] = {
        "connections": {DEFAULT_CONNECTION: connection},
        "apps": {
            "models": {
                "models": ["app.db.models"],
                "default_connection": DEFAULT_CONNECTION,
                # 저장소 루트의 migrations/ 패키지
                "migrations": "migrations",
            },
        },
        "use_tz": True,
        "timezone": "UTC",
    }
    if msghub_database_url:
        config["connections"][MSGHUB_CONNECTION] = expand_db_url(msghub_database_url)
        config["apps"][MSGHUB_CONNECTION] = {
            "models": ["app.integrations.msghub.models"],
            "default_connection": MSGHUB_CONNECTION,
        }
    return config


def __getattr__(name: str) -> Any:
    """마이그레이션 CLI 가 `TORTOISE_ORM` 을 읽는 순간에 설정을 만든다 (PEP 562).

    모듈 변수로 바로 만들면 이 모듈을 import 하기만 해도 DATABASE_URL 이 있어야 한다.
    그러면 .env 가 없는 CI 에서 테스트가 import 단계에서 실패한다. 앱은 이 값을 쓰지 않고
    시작할 때 build_tortoise_config() 로 새로 만든다.
    """
    if name == "TORTOISE_ORM":
        return build_tortoise_config(get_settings().database_url, get_settings().msghub_url)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
