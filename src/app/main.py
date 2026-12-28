"""앱 팩토리. 라우터·미들웨어·예외 핸들러를 등록하는 일만 한다."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from tortoise.contrib.fastapi import RegisterTortoise

from app.api import api_router
from app.auth.exceptions import RefreshCookieClearedError
from app.auth.router import handle_refresh_cookie_cleared
from app.core.config import get_settings
from app.core.exceptions import REQUEST_ID_HEADER, register_exception_handlers
from app.core.logging import configure_logging
from app.core.middleware import RequestContextMiddleware
from app.db.config import build_tortoise_config
from app.health.router import router as health_router
from app.worker import run_background_workers


def create_app() -> FastAPI:
    # 설정은 get_settings() 한 곳에서만 읽는다. 응답 envelope 등 다른 모듈도 같은 함수를 쓰므로,
    # 여기서 따로 설정을 받으면 두 값이 어긋난다. 테스트는 환경 변수를 바꾸고
    # get_settings.cache_clear() 를 호출한다.
    settings = get_settings()
    configure_logging(settings)

    app = FastAPI(
        title=settings.app_name,
        version=settings.api_version,
        docs_url="/docs" if settings.docs_enabled else None,
        redoc_url="/redoc" if settings.docs_enabled else None,
        openapi_url="/openapi.json" if settings.docs_enabled else None,
        lifespan=_lifespan,
    )

    # 나중에 추가한 미들웨어가 바깥에서 돈다.
    # 요청 ID 미들웨어를 가장 바깥에 두어 CORS 응답에도 헤더가 붙게 한다.
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
            expose_headers=[REQUEST_ID_HEADER],
        )
    app.add_middleware(RequestContextMiddleware)

    register_exception_handlers(app)
    # 공통 핸들러보다 좁은 예외라 이 예외에는 이 핸들러가 쓰인다.
    app.add_exception_handler(RefreshCookieClearedError, handle_refresh_cookie_cleared)

    app.include_router(health_router)
    app.include_router(api_router)
    return app


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    """앱이 뜰 때 DB 연결 풀을 열고 작업을 돌린다. 내려갈 때 작업을 멈추고 풀을 닫는다.

    테이블은 만들지 않는다 (generate_schemas 금지). 스키마 변경은 마이그레이션으로만 한다.
    """
    settings = get_settings()
    config = build_tortoise_config(settings.database_url, settings.msghub_url)
    async with RegisterTortoise(app, config=config), run_background_workers(settings):
        yield


app = create_app()
