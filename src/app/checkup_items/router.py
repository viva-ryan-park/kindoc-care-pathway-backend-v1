from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, status

from app.auth.dependencies import get_client_info, get_current_admin
from app.auth.schemas import ClientInfo, CurrentAccount
from app.checkup_items.dependencies import get_checkup_item_service
from app.checkup_items.schemas import (
    LargeCheckupCreateRequest,
    LargeCheckupResponse,
    LargeCheckupTreeItem,
    LargeCheckupTreeQuery,
    LargeCheckupUpdateRequest,
    MiddleCheckupCreateRequest,
    MiddleCheckupResponse,
    MiddleCheckupUpdateRequest,
    SmallCheckupCreateRequest,
    SmallCheckupCriteriaResponse,
    SmallCheckupCriteriaUpdateRequest,
    SmallCheckupListItem,
    SmallCheckupListQuery,
    SmallCheckupResponse,
    SmallCheckupUpdateRequest,
)
from app.checkup_items.service import CheckupItemService
from app.core.responses import ApiResponse, ok

# 검사항목 관리는 관리자 누구나 쓴다. 병원 담당자는 403 ADMIN_REQUIRED.
large_checkup_router = APIRouter(
    prefix="/large-checkups", tags=["검사항목"], dependencies=[Depends(get_current_admin)]
)

middle_checkup_router = APIRouter(
    prefix="/middle-checkups", tags=["검사항목"], dependencies=[Depends(get_current_admin)]
)

small_checkup_router = APIRouter(
    prefix="/small-checkups", tags=["검사항목"], dependencies=[Depends(get_current_admin)]
)


@large_checkup_router.get(
    "",
    response_model=ApiResponse[list[LargeCheckupTreeItem]],
    status_code=status.HTTP_200_OK,
    summary="분류 트리뷰",
)
async def list_large_checkups(
    query: Annotated[LargeCheckupTreeQuery, Query()],
    service: Annotated[CheckupItemService, Depends(get_checkup_item_service)],
) -> ApiResponse[list[LargeCheckupTreeItem]]:
    """대분류와 그 아래 중분류. 둘 다 코드 뒤 숫자 순서 (CA2 가 CA10 보다 앞).

    search 가 있으면 맞는 대분류는 중분류를 모두, 중분류만 맞는 대분류는 맞는 중분류만 담고,
    맞는 것이 없는 대분류는 뺀다. 결과가 없으면 빈 배열.
    """
    return ok(await service.list_large_checkups(query))


@large_checkup_router.post(
    "",
    response_model=ApiResponse[LargeCheckupResponse],
    status_code=status.HTTP_201_CREATED,
    summary="대분류 등록",
)
async def create_large_checkup(
    request: LargeCheckupCreateRequest,
    current_account: Annotated[CurrentAccount, Depends(get_current_admin)],
    client: Annotated[ClientInfo, Depends(get_client_info)],
    service: Annotated[CheckupItemService, Depends(get_checkup_item_service)],
) -> ApiResponse[LargeCheckupResponse]:
    """코드 중복은 따로 미리 확인하지 않고 저장할 때 막는다.

    - 409 LARGE_CHECKUP_CODE_DUPLICATED: 이미 있는 코드
    - 400 VALIDATION_ERROR: 코드가 CA 뒤 숫자가 아님(0 으로 시작 포함), 이름이 비었거나 30자 넘음
    """
    return ok(await service.create_large_checkup(request, current_account, client))


@large_checkup_router.patch(
    "/{largeCheckupId}",
    response_model=ApiResponse[LargeCheckupResponse],
    status_code=status.HTTP_200_OK,
    summary="대분류 수정",
)
async def update_large_checkup(
    # 경로의 이름도 밖에 보이므로 camelCase 로 둔다 (문서, 검증 오류 위치).
    large_checkup_id: Annotated[int, Path(alias="largeCheckupId", description="대분류 번호")],
    request: LargeCheckupUpdateRequest,
    current_account: Annotated[CurrentAccount, Depends(get_current_admin)],
    client: Annotated[ClientInfo, Depends(get_client_info)],
    service: Annotated[CheckupItemService, Depends(get_checkup_item_service)],
) -> ApiResponse[LargeCheckupResponse]:
    """이름만 바꾼다. 코드는 바꿀 수 없다 (보내면 400).

    - 404 LARGE_CHECKUP_NOT_FOUND: 없는 대분류
    - 400 VALIDATION_ERROR: 이름이 비었거나 30자 넘음, code 등 모르는 칸
    """
    return ok(
        await service.update_large_checkup(large_checkup_id, request, current_account, client)
    )


@middle_checkup_router.post(
    "",
    response_model=ApiResponse[MiddleCheckupResponse],
    status_code=status.HTTP_201_CREATED,
    summary="중분류 등록",
)
async def create_middle_checkup(
    request: MiddleCheckupCreateRequest,
    current_account: Annotated[CurrentAccount, Depends(get_current_admin)],
    client: Annotated[ClientInfo, Depends(get_client_info)],
    service: Annotated[CheckupItemService, Depends(get_checkup_item_service)],
) -> ApiResponse[MiddleCheckupResponse]:
    """코드 중복은 따로 미리 확인하지 않고 저장할 때 막는다.

    - 404 LARGE_CHECKUP_NOT_FOUND: 없는 대분류
    - 409 MIDDLE_CHECKUP_CODE_DUPLICATED: 이미 있는 코드
    - 400 VALIDATION_ERROR: 코드가 EX 뒤 숫자가 아님(0 으로 시작 포함), 이름이 비었거나 30자 넘음
    """
    return ok(await service.create_middle_checkup(request, current_account, client))


@middle_checkup_router.patch(
    "/{middleCheckupId}",
    response_model=ApiResponse[MiddleCheckupResponse],
    status_code=status.HTTP_200_OK,
    summary="중분류 수정",
)
async def update_middle_checkup(
    # 경로의 이름도 밖에 보이므로 camelCase 로 둔다 (문서, 검증 오류 위치).
    middle_checkup_id: Annotated[int, Path(alias="middleCheckupId", description="중분류 번호")],
    request: MiddleCheckupUpdateRequest,
    current_account: Annotated[CurrentAccount, Depends(get_current_admin)],
    client: Annotated[ClientInfo, Depends(get_client_info)],
    service: Annotated[CheckupItemService, Depends(get_checkup_item_service)],
) -> ApiResponse[MiddleCheckupResponse]:
    """이름과 대분류를 바꾼다. 대분류를 옮기면 하위 소분류의 대분류도 함께 바뀐다.
    코드는 바꿀 수 없다 (보내면 400).

    - 404 MIDDLE_CHECKUP_NOT_FOUND: 없는 중분류
    - 404 LARGE_CHECKUP_NOT_FOUND: 옮길 대분류가 없음
    - 400 VALIDATION_ERROR: 이름이 비었거나 30자 넘음, code 등 모르는 칸
    """
    return ok(
        await service.update_middle_checkup(middle_checkup_id, request, current_account, client)
    )


@small_checkup_router.get(
    "",
    response_model=ApiResponse[list[SmallCheckupListItem]],
    status_code=status.HTTP_200_OK,
    summary="소분류 목록",
)
async def list_small_checkups(
    query: Annotated[SmallCheckupListQuery, Query()],
    service: Annotated[CheckupItemService, Depends(get_checkup_item_service)],
) -> ApiResponse[list[SmallCheckupListItem]]:
    """페이지 없이 모두 준다. 코드 뒤 숫자 순서 (CH2 가 CH10 보다 앞). 조건은 모두 AND.

    largeCheckupId 와 middleCheckupId 를 함께 보내면 둘 다 맞는 것만 (중분류가 그 대분류
    아래가 아니면 빈 배열). 없는 분류 번호도 빈 배열.
    """
    return ok(await service.list_small_checkups(query))


@small_checkup_router.post(
    "",
    response_model=ApiResponse[SmallCheckupResponse],
    status_code=status.HTTP_201_CREATED,
    summary="소분류 등록",
)
async def create_small_checkup(
    request: SmallCheckupCreateRequest,
    current_account: Annotated[CurrentAccount, Depends(get_current_admin)],
    client: Annotated[ClientInfo, Depends(get_client_info)],
    service: Annotated[CheckupItemService, Depends(get_checkup_item_service)],
) -> ApiResponse[SmallCheckupResponse]:
    """판정 항목이 아닌 것으로 만든다. 응답은 소분류 상세와 같다.

    - 404 MIDDLE_CHECKUP_NOT_FOUND: 없는 중분류
    - 409 SMALL_CHECKUP_CODE_DUPLICATED: 이미 있는 코드
    - 400 VALIDATION_ERROR: 코드가 CH 뒤 숫자가 아님(0 으로 시작 포함), 이름이 비었거나 50자 넘음,
      단위가 30자 넘음, isEvaluationUse 등 모르는 칸
    """
    return ok(await service.create_small_checkup(request, current_account, client))


@small_checkup_router.get(
    "/{smallCheckupId}",
    response_model=ApiResponse[SmallCheckupResponse],
    status_code=status.HTTP_200_OK,
    summary="소분류 상세",
)
async def get_small_checkup(
    # 경로의 이름도 밖에 보이므로 camelCase 로 둔다 (문서, 검증 오류 위치).
    small_checkup_id: Annotated[int, Path(alias="smallCheckupId", description="소분류 번호")],
    service: Annotated[CheckupItemService, Depends(get_checkup_item_service)],
) -> ApiResponse[SmallCheckupResponse]:
    """해석 기준(criteria)은 지금 쓰는 것 하나다. 아직 없으면 null.

    - 404 SMALL_CHECKUP_NOT_FOUND: 없는 소분류
    """
    return ok(await service.get_small_checkup(small_checkup_id))


@small_checkup_router.patch(
    "/{smallCheckupId}",
    response_model=ApiResponse[SmallCheckupResponse],
    status_code=status.HTTP_200_OK,
    summary="소분류 수정",
)
async def update_small_checkup(
    small_checkup_id: Annotated[int, Path(alias="smallCheckupId", description="소분류 번호")],
    request: SmallCheckupUpdateRequest,
    current_account: Annotated[CurrentAccount, Depends(get_current_admin)],
    client: Annotated[ClientInfo, Depends(get_client_info)],
    service: Annotated[CheckupItemService, Depends(get_checkup_item_service)],
) -> ApiResponse[SmallCheckupResponse]:
    """보낸 칸만 바꾼다. 중분류를 옮기면 대분류도 함께 바뀐다. 코드는 바꿀 수 없다 (보내면 400).
    응답은 소분류 상세와 같다.

    - 404 SMALL_CHECKUP_NOT_FOUND: 없는 소분류
    - 404 MIDDLE_CHECKUP_NOT_FOUND: 옮길 중분류가 없음
    - 422 SMALL_CHECKUP_EVALUATION_LOCKED: 판정 항목의 분류 말고 다른 칸을 바꿈
    - 400 VALIDATION_ERROR: 형식이 틀림, code·isEvaluationUse 등 모르는 칸
    """
    return ok(
        await service.update_small_checkup(small_checkup_id, request, current_account, client)
    )


@small_checkup_router.put(
    "/{smallCheckupId}/criteria",
    response_model=ApiResponse[SmallCheckupCriteriaResponse],
    status_code=status.HTTP_200_OK,
    summary="해석 기준 바꾸기",
)
async def replace_small_checkup_criteria(
    small_checkup_id: Annotated[int, Path(alias="smallCheckupId", description="소분류 번호")],
    request: SmallCheckupCriteriaUpdateRequest,
    current_account: Annotated[CurrentAccount, Depends(get_current_admin)],
    client: Annotated[ClientInfo, Depends(get_client_info)],
    service: Annotated[CheckupItemService, Depends(get_checkup_item_service)],
) -> ApiResponse[SmallCheckupCriteriaResponse]:
    """11칸을 모두 보낸다 (값이 없는 칸은 null). 지금 기준은 이력으로 남기고 새 기준을 쓴다.
    기준이 없던 소분류는 첫 기준이 생긴다. 지금 기준과 모두 같으면 아무것도 바꾸지 않는다.
    응답은 지금 쓰는 기준이다.

    판정 방식(detailGraphType)과 기본 그래프 종류(basicGraphType)는 1→3, 2→4, 3→2, 5→0 짝만 쓴다.

    - 404 SMALL_CHECKUP_NOT_FOUND: 없는 소분류
    - 422 SMALL_CHECKUP_EVALUATION_LOCKED: 판정 항목
    - 422 SMALL_CHECKUP_CRITERIA_GRAPH_TYPE_INVALID: 판정 방식과 기본 그래프 종류가 짝이 아님
    - 422 SMALL_CHECKUP_CRITERIA_RANGE_INVALID: 최솟값이 최댓값보다 큼
    - 400 VALIDATION_ERROR: 칸이 빠졌거나 형식이 틀림, 모르는 칸
    """
    return ok(
        await service.replace_small_checkup_criteria(
            small_checkup_id, request, current_account, client
        )
    )
