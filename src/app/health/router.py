from fastapi import APIRouter, status

from app.core.responses import ApiResponse, ok
from app.health.schemas import HealthResponse

router = APIRouter(tags=["health"])


@router.get(
    "/health",
    response_model=ApiResponse[HealthResponse],
    status_code=status.HTTP_200_OK,
    summary="헬스 체크",
)
async def get_health() -> ApiResponse[HealthResponse]:
    """로드밸런서·컨테이너 실행 환경이 컨테이너가 요청을 받을 수 있는지 확인한다. /api/v1 밖에 연다.

    DB 는 확인하지 않는다 — DB 가 잠깐 끊겨도 모든 컨테이너가 비정상으로 빠지는 일을 막는다.
    """
    return ok(HealthResponse(status="ok"))
