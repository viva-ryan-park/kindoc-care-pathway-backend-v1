from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, status

from app.auth.dependencies import get_client_info, get_current_admin
from app.auth.schemas import ClientInfo, CurrentAccount
from app.core.responses import ApiResponse, ok
from app.small_checkups.dependencies import get_small_checkup_service
from app.small_checkups.schemas import (
    SmallCheckupCreateRequest,
    SmallCheckupCriteriaHistoryItem,
    SmallCheckupCriteriaResponse,
    SmallCheckupCriteriaUpdateRequest,
    SmallCheckupListItem,
    SmallCheckupListQuery,
    SmallCheckupResponse,
    SmallCheckupUpdateRequest,
)
from app.small_checkups.service import SmallCheckupService

small_checkup_router = APIRouter(
    prefix="/small-checkups", tags=["검사항목"], dependencies=[Depends(get_current_admin)]
)


@small_checkup_router.get(
    "",
    response_model=ApiResponse[list[SmallCheckupListItem]],
    status_code=status.HTTP_200_OK,
    summary="소분류 목록",
)
async def list_small_checkups(
    query: Annotated[SmallCheckupListQuery, Query()],
    service: Annotated[SmallCheckupService, Depends(get_small_checkup_service)],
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
    service: Annotated[SmallCheckupService, Depends(get_small_checkup_service)],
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
    service: Annotated[SmallCheckupService, Depends(get_small_checkup_service)],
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
    service: Annotated[SmallCheckupService, Depends(get_small_checkup_service)],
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
    service: Annotated[SmallCheckupService, Depends(get_small_checkup_service)],
) -> ApiResponse[SmallCheckupCriteriaResponse]:
    """11칸과 사유(reason)를 모두 보낸다 (값이 없는 칸은 null). 지금 기준은 이력으로 남기고
    새 기준을 쓴다. 새 기준과 감사 기록에 바꾼 관리자와 사유를 남긴다.
    기준이 없던 소분류는 첫 기준이 생긴다. 지금 기준과 모두 같으면 아무것도 바꾸지 않는다.
    응답은 지금 쓰는 기준이다.

    판정 방식(detailGraphType)과 기본 그래프 종류(basicGraphType)는 1→3, 2→4, 3→2, 5→0 짝만 쓴다.

    - 404 SMALL_CHECKUP_NOT_FOUND: 없는 소분류
    - 422 SMALL_CHECKUP_EVALUATION_LOCKED: 판정 항목
    - 422 SMALL_CHECKUP_CRITERIA_GRAPH_TYPE_INVALID: 판정 방식과 기본 그래프 종류가 짝이 아님
    - 422 SMALL_CHECKUP_CRITERIA_RANGE_INVALID: 최솟값이 최댓값보다 큼
    - 400 VALIDATION_ERROR: 칸이 빠졌거나 형식이 틀림, 모르는 칸, 사유가 비었거나 255자를 넘음
    """
    return ok(
        await service.replace_small_checkup_criteria(
            small_checkup_id, request, current_account, client
        )
    )


@small_checkup_router.get(
    "/{smallCheckupId}/criteria-histories",
    response_model=ApiResponse[list[SmallCheckupCriteriaHistoryItem]],
    status_code=status.HTTP_200_OK,
    summary="해석 기준 변경 이력",
)
async def list_criteria_histories(
    small_checkup_id: Annotated[int, Path(alias="smallCheckupId", description="소분류 번호")],
    service: Annotated[SmallCheckupService, Depends(get_small_checkup_service)],
) -> ApiResponse[list[SmallCheckupCriteriaHistoryItem]]:
    """기준을 바꿀 때마다 생긴 기준을 모두 준다.

    페이지 없이 최신순, 같은 시각이면 번호가 큰 것 먼저.

    줄마다 그때의 기준 11칸 전체를 준다. 이전 값은 바로 아래 줄과 비교한다.
    바꾼 관리자·사유가 없는 줄(마이그레이션으로 넣은 기준)은 null 이다. 판정 항목도 똑같이 준다.
    기준이 한 번도 없으면 빈 목록이다.

    - 404 SMALL_CHECKUP_NOT_FOUND: 없는 소분류
    """
    return ok(await service.list_criteria_histories(small_checkup_id))
