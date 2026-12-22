from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, status

from app.auth.dependencies import get_client_info, get_current_account, get_current_admin
from app.auth.schemas import ClientInfo, CurrentAccount
from app.checkup_centers.dependencies import get_checkup_center_service
from app.checkup_centers.schemas import (
    CENTER_CODE_MAX_LENGTH,
    CENTER_CODE_PATTERN,
    AccessibleCenterItem,
    CenterGroupResponse,
    CheckupCenterCreateRequest,
    CheckupCenterListItem,
    CheckupCenterListQuery,
    CheckupCenterResponse,
    CheckupCenterUpdateRequest,
)
from app.checkup_centers.service import CheckupCenterService
from app.core.responses import ApiResponse, PageResponse, ok

# 센터·병원대분류 관리는 관리자만 쓴다. 병원 담당자는 403 ADMIN_REQUIRED.
router = APIRouter(
    prefix="/checkup-centers", tags=["센터"], dependencies=[Depends(get_current_admin)]
)
# 로그인한 계정이면 누구나 부른다. /{centerId} 보다 먼저 맞도록 api.py 에서 앞에 등록한다.
accessible_center_router = APIRouter(prefix="/checkup-centers", tags=["센터"])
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


@router.post(
    "",
    response_model=ApiResponse[CheckupCenterResponse],
    status_code=status.HTTP_201_CREATED,
    summary="센터 등록",
)
async def create_checkup_center(
    request: CheckupCenterCreateRequest,
    current_account: Annotated[CurrentAccount, Depends(get_current_admin)],
    client: Annotated[ClientInfo, Depends(get_client_info)],
    service: Annotated[CheckupCenterService, Depends(get_checkup_center_service)],
) -> ApiResponse[CheckupCenterResponse]:
    """병원대분류는 이름으로 찾고 없으면 만든다. 응답은 센터 상세와 같다.

    - 404 HOSPITAL_CATEGORY_NOT_FOUND: 없는 병원카테고리 이름
    - 409 CENTER_CODE_DUPLICATED: 이미 있는 병원코드
    - 400 VALIDATION_ERROR: 형식이 틀림, 병원대분류가 있는데 이름이 비어 있음,
      병원대분류가 없는데 범위가 CENTER_GROUP
    """
    return ok(await service.create_checkup_center(request, current_account, client))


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


@router.put(
    "/{centerId}",
    response_model=ApiResponse[CheckupCenterResponse],
    status_code=status.HTTP_200_OK,
    summary="센터 수정",
)
async def update_checkup_center(
    center_id: Annotated[int, Path(alias="centerId", description="센터 번호")],
    request: CheckupCenterUpdateRequest,
    current_account: Annotated[CurrentAccount, Depends(get_current_admin)],
    client: Annotated[ClientInfo, Depends(get_client_info)],
    service: Annotated[CheckupCenterService, Depends(get_checkup_center_service)],
) -> ApiResponse[CheckupCenterResponse]:
    """모든 칸을 받아 통째로 바꾼다. 병원코드는 바꾸지 않는다. 응답은 센터 상세와 같다.

    - 404 CENTER_NOT_FOUND: 없는 센터
    - 404 HOSPITAL_CATEGORY_NOT_FOUND: 없는 병원카테고리 이름
    - 400 VALIDATION_ERROR: 칸이 빠졌거나 형식이 틀림, code 처럼 받지 않는 칸을 보냄,
      병원대분류가 있는데 이름이 비어 있음, 병원대분류가 없는데 범위가 CENTER_GROUP
    """
    return ok(await service.update_checkup_center(center_id, request, current_account, client))


@router.delete(
    "/{centerId}",
    response_model=None,
    status_code=status.HTTP_204_NO_CONTENT,
    summary="센터 삭제",
)
async def delete_checkup_center(
    center_id: Annotated[int, Path(alias="centerId", description="센터 번호")],
    current_account: Annotated[CurrentAccount, Depends(get_current_admin)],
    client: Annotated[ClientInfo, Depends(get_client_info)],
    service: Annotated[CheckupCenterService, Depends(get_checkup_center_service)],
) -> None:
    """계정이 붙지 않은 센터만 지운다. 병원대분류는 그대로 둔다.

    - 404 CENTER_NOT_FOUND: 없는 센터
    - 409 CENTER_IN_USE: 계정이나 검진 결과가 붙은 센터. 삭제 대신 운영 여부를 끈다
    """
    await service.delete_checkup_center(center_id, current_account, client)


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


@accessible_center_router.get(
    "/accessible",
    response_model=ApiResponse[list[AccessibleCenterItem]],
    status_code=status.HTTP_200_OK,
    summary="내가 볼 수 있는 센터 목록",
)
async def list_accessible_centers(
    current_account: Annotated[CurrentAccount, Depends(get_current_account)],
    service: Annotated[CheckupCenterService, Depends(get_checkup_center_service)],
) -> ApiResponse[list[AccessibleCenterItem]]:
    """병원 필터·등록 화면의 센터 선택지. 페이지 없이 병원명 순서로 모두 준다.

    - 관리자: 모든 센터 (운영하지 않는 센터도)
    - 병원 담당자: 접근 범위 안의 운영 센터 (CENTER 자기 센터, CENTER_GROUP 같은 그룹)
    - 각 센터에 운영 여부(isOperation)를 준다. 병원 담당자는 운영 센터만 받으므로 늘 true 다.
    """
    return ok(await service.list_accessible_centers(current_account))
