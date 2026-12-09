"""/api/v1 아래의 도메인 라우터를 모은다. 새 도메인은 여기에 include_router 한다."""

from fastapi import APIRouter

api_router = APIRouter(prefix="/api/v1")
