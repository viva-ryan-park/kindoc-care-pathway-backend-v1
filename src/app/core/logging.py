"""loguru 설정 (ADR 0009). 출력 설정은 이 모듈에서만 바꾼다.

- LOG_JSON=true  : 한 줄 JSON. 키워드 인자와 요청 컨텍스트(request_id 등)가 최상위 필드가 된다.
- LOG_JSON=false : 사람이 읽는 색 출력 (로컬).
- uvicorn·gunicorn·Tortoise 가 쓰는 표준 logging 도 loguru 로 넘겨 같은 형식으로 낸다.
"""

import json
import logging
import sys
import traceback
from datetime import UTC
from typing import TYPE_CHECKING, Any

from loguru import logger

if TYPE_CHECKING:
    from loguru import Record

from app.core.config import Settings

# 표준 logging 을 쓰는 라이브러리. 자기 handler 를 지우고 root(→ loguru)로 넘긴다.
_STDLIB_LOGGERS = ("uvicorn", "uvicorn.error", "gunicorn", "gunicorn.error", "tortoise")
# 접근 로그는 RequestContextMiddleware 가 요청 ID 와 함께 남기므로 서버의 접근 로그는 끈다.
_SILENCED_LOGGERS = ("uvicorn.access", "gunicorn.access")

# httpx 는 요청 주소를 로그로 남긴다. 포트원은 주소에 본인인증 번호가 들어 있어 남기지 않는다.
# 요청 결과는 integrations/portone 이 인증 번호 없이 따로 남긴다.
_HTTPX_HIDDEN_URL = "https://api.iamport.kr/"

_CONSOLE_FORMAT = (
    "<green>{time:HH:mm:ss.SSS}</green> | <level>{level: <8}</level> | "
    "<cyan>{name}</cyan> | <level>{message}</level> | {extra}"
)


def configure_logging(settings: Settings) -> None:
    """앱 시작 시 한 번 호출한다."""
    logger.remove()
    if settings.log_json:
        logger.add(_write_json, level=settings.log_level)
    else:
        logger.add(sys.stderr, level=settings.log_level, format=_CONSOLE_FORMAT)

    # root 레벨을 LOG_LEVEL 과 맞춘다. 0(전부)으로 두면 Tortoise 가 쿼리마다 DEBUG 레코드를
    # 만들었다가 loguru 에서 버려 운영에서 쓸데없는 비용이 든다.
    logging.basicConfig(handlers=[_InterceptHandler()], level=settings.log_level, force=True)
    for name in _STDLIB_LOGGERS:
        stdlib_logger = logging.getLogger(name)
        stdlib_logger.handlers = []
        stdlib_logger.propagate = True
    for name in _SILENCED_LOGGERS:
        logging.getLogger(name).disabled = True
    # 같은 함수는 여러 번 더해도 한 번만 붙는다
    logging.getLogger("httpx").addFilter(_is_httpx_url_loggable)


def _is_httpx_url_loggable(record: logging.LogRecord) -> bool:
    return _HTTPX_HIDDEN_URL not in record.getMessage()


def _write_json(message: Any) -> None:
    record = message.record
    payload: dict[str, Any] = {
        "timestamp": record["time"].astimezone(UTC).isoformat(),
        "level": record["level"].name,
        "event": record["message"],
        "logger": record["name"],
        **record["extra"],
    }
    if record["exception"] is not None:
        error_type, error, error_traceback = record["exception"]
        payload["exception"] = "".join(
            traceback.format_exception(error_type, error, error_traceback)
        )
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, default=str) + "\n")
    sys.stdout.flush()


class _InterceptHandler(logging.Handler):
    """표준 logging 레코드를 loguru 로 넘긴다 (loguru 문서의 권장 방식)."""

    def emit(self, record: logging.LogRecord) -> None:
        level: str | int
        try:
            level = logger.level(record.levelname).name
        except ValueError:
            level = record.levelno

        # logger 이름은 원래 표준 logging 이름(uvicorn.error, tortoise 등)을 그대로 쓴다.
        # 호출 프레임을 거슬러 올라가 계산하는 방식은 다른 라이브러리가 logging 을 감싸면 어긋난다.
        def use_stdlib_name(log: Record) -> None:
            log["name"] = record.name

        logger.patch(use_stdlib_name).opt(exception=record.exc_info).log(level, record.getMessage())
