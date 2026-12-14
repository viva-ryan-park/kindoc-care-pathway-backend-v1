from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, status

from app.auth.dependencies import get_current_admin
from app.checkup_centers.dependencies import get_checkup_center_service
from app.checkup_centers.schemas import (
    CENTER_CODE_MAX_LENGTH,
    CENTER_CODE_PATTERN,
    CenterGroupResponse,
    CheckupCenterListItem,
    CheckupCenterListQuery,
    CheckupCenterResponse,
)
from app.checkup_centers.service import CheckupCenterService
from app.core.responses import ApiResponse, PageResponse, ok

# 센터·병원대분류 관리는 관리자만 쓴다. 병원 담당자는 403 ADMIN_REQUIRED.
router = APIRouter(
    prefix="/checkup-centers", tags=["센터"], dependencies=[Depends(get_current_admin)]
)
center_group_router = APIRouter(
    prefix="/center-groups", tags=["센터"], dependencies=[Depends(get_current_admin)]
)


@router.get(
    "",
    response_model=ApiResponse[PageResponse[CheckupCenterListItem]],
    status_code=status.HTTP_200_OK,
    summary="센터 목록",
)
async def list_checkup_centers(
    query: Annotated[CheckupCenterListQuery, Query()],
    service: Annotated[CheckupCenterService, Depends(get_checkup_center_service)],
) -> ApiResponse[PageResponse[CheckupCenterListItem]]:
    """최근에 고친 순서. 운영 여부와 관계없이 모든 센터를 본다.

    - 404 HOSPITAL_CATEGORY_NOT_FOUND: 없는 병원카테고리 코드로 거름
    """
    return ok(await service.list_checkup_centers(query))


@router.get(
    "/codes/{code}",
    response_model=ApiResponse[None],
    status_code=status.HTTP_200_OK,
    summary="병원코드 중복 체크",
)
async def check_center_code(
    code: Annotated[
        str,
        Path(
            pattern=CENTER_CODE_PATTERN,
            max_length=CENTER_CODE_MAX_LENGTH,
            description="병원코드 (H 뒤에 숫자, 30자 이하)",
        ),
    ],
    service: Annotated[CheckupCenterService, Depends(get_checkup_center_service)],
) -> ApiResponse[None]:
    """새 센터에 쓸 수 있으면 200.

    - 409 CENTER_CODE_DUPLICATED: 이미 있는 병원코드
    - 400 VALIDATION_ERROR: 형식이 틀림
    """
    await service.ensure_center_code_available(code)
    return ok(None)


@router.get(
    "/{centerId}",
    response_model=ApiResponse[CheckupCenterResponse],
    status_code=status.HTTP_200_OK,
    summary="센터 상세",
)
async def get_checkup_center(
    # 경로의 이름도 밖에 보이므로 camelCase 로 둔다 (문서, 검증 오류 위치).
    center_id: Annotated[int, Path(alias="centerId", description="센터 번호")],
    service: Annotated[CheckupCenterService, Depends(get_checkup_center_service)],
) -> ApiResponse[CheckupCenterResponse]:
    """- 404 CENTER_NOT_FOUND: 없는 센터"""
    return ok(await service.get_checkup_center(center_id))


@center_group_router.get(
    "",
    response_model=ApiResponse[list[CenterGroupResponse]],
    status_code=status.HTTP_200_OK,
    summary="병원대분류 목록",
)
async def list_center_groups(
    service: Annotated[CheckupCenterService, Depends(get_checkup_center_service)],
) -> ApiResponse[list[CenterGroupResponse]]:
    """모든 병원대분류. 번호 순서."""
    return ok(await service.list_center_groups())
