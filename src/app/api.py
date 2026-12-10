"""/api/v1 아래의 도메인 라우터를 모은다. 새 도메인은 여기에 include_router 한다."""

from fastapi import APIRouter

from app.account_management.router import router as account_management_router
from app.accounts.router import router as accounts_router
from app.auth_sessions.router import router as auth_sessions_router

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth_sessions_router)
api_router.include_router(accounts_router)
api_router.include_router(account_management_router)
