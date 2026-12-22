from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, status

from app.accounts.dependencies import get_account_service
from app.accounts.schemas import (
    AccountCreateRequest,
    AccountDetailResponse,
    AccountListItem,
    AccountListQuery,
    AccountPasswordResetRequest,
    AccountResponse,
    AccountStatusUpdateRequest,
    AccountUpdateRequest,
)
from app.accounts.service import AccountService
from app.auth.dependencies import (
    get_client_info,
    get_current_account_before_password_change,
    get_current_account_manager,
    get_current_admin,
)
from app.auth.schemas import ClientInfo, CurrentAccount
from app.core.config import Settings, get_settings
from app.core.responses import ApiResponse, PageResponse, ok

router = APIRouter(prefix="/accounts", tags=["계정"])


@router.get(
    "/me",
    response_model=ApiResponse[AccountResponse],
    status_code=status.HTTP_200_OK,
    summary="내 정보",
)
async def get_my_account(
    # 비밀번호를 바꿔야 하는 계정도 화면이 이름·변경 필요 여부를 보여 줄 수 있게 막지 않는다.
    current_account: Annotated[CurrentAccount, Depends(get_current_account_before_password_change)],
    service: Annotated[AccountService, Depends(get_account_service)],
) -> ApiResponse[AccountResponse]:
    """로그인한 계정의 정보. 액세스 토큰이 맞지 않으면 401 UNAUTHENTICATED.

    비밀번호를 바꿔야 하는 계정도 받을 수 있다 (is_password_change_required 가 참).
    """
    return ok(await service.get_account(current_account.id))


@router.get(
    "",
    response_model=ApiResponse[PageResponse[AccountListItem]],
    status_code=status.HTTP_200_OK,
    summary="계정 목록",
    # 관리자는 누구나 본다. 병원 담당자는 403 ADMIN_REQUIRED.
    dependencies=[Depends(get_current_admin)],
)
async def list_accounts(
    query: Annotated[AccountListQuery, Query()],
    service: Annotated[AccountService, Depends(get_account_service)],
) -> ApiResponse[PageResponse[AccountListItem]]:
    """만든 순서. 사용 여부와 관계없이 모든 계정을 본다."""
    return ok(await service.list_accounts(query))


@router.get(
    "/{accountId}",
    response_model=ApiResponse[AccountDetailResponse],
    status_code=status.HTTP_200_OK,
    summary="계정 상세",
    # 전화번호·접속 기록이 있어 계정 관리자만 본다 (목록은 관리자 누구나).
    dependencies=[Depends(get_current_account_manager)],
)
async def get_account(
    # 경로의 이름도 밖에 보이므로 camelCase 로 둔다 (문서, 검증 오류 위치).
    account_id: Annotated[int, Path(alias="accountId", description="계정 번호")],
    service: Annotated[AccountService, Depends(get_account_service)],
) -> ApiResponse[AccountDetailResponse]:
    """계정 관리자만 쓴다.

    - 403 ACCOUNT_MANAGER_REQUIRED: 계정 관리 권한이 없음 (병원 담당자는 ADMIN_REQUIRED)
    - 404 ACCOUNT_NOT_FOUND: 없는 계정
    """
    return ok(await service.get_account_detail(account_id))


@router.post(
    "",
    response_model=ApiResponse[AccountDetailResponse],
    status_code=status.HTTP_201_CREATED,
    summary="계정 만들기",
)
async def create_account(
    request: AccountCreateRequest,
    current_account: Annotated[CurrentAccount, Depends(get_current_account_manager)],
    client: Annotated[ClientInfo, Depends(get_client_info)],
    service: Annotated[AccountService, Depends(get_account_service)],
) -> ApiResponse[AccountDetailResponse]:
    """계정 관리자만 쓴다. 응답은 계정 상세와 같다.

    서버가 서비스 구분(PATHWAY)을 넣고, 처음 로그인할 때 비밀번호를 바꾸게 한다.

    - 400 VALIDATION_ERROR: 형식이 틀림, 비밀번호 규칙 위반, 병원 담당자인데 센터가 없음,
      관리자인데 센터가 있음, 병원 담당자에게 계정 관리 권한을 줌
    - 403 ACCOUNT_MANAGER_REQUIRED: 계정 관리 권한이 없음 (병원 담당자는 ADMIN_REQUIRED)
    - 404 CENTER_NOT_FOUND: 없는 센터
    - 409 ACCOUNT_EMAIL_DUPLICATED: 이미 있는 이메일
    - 422 CENTER_NOT_OPERATING: 운영하지 않는 센터
    """
    return ok(await service.create_managed_account(request, current_account, client))


@router.put(
    "/{accountId}",
    response_model=ApiResponse[AccountDetailResponse],
    status_code=status.HTTP_200_OK,
    summary="계정 고치기",
)
async def update_account(
    account_id: Annotated[int, Path(alias="accountId", description="계정 번호")],
    request: AccountUpdateRequest,
    current_account: Annotated[CurrentAccount, Depends(get_current_account_manager)],
    client: Annotated[ClientInfo, Depends(get_client_info)],
    service: Annotated[AccountService, Depends(get_account_service)],
) -> ApiResponse[AccountDetailResponse]:
    """계정 관리자만 쓴다. 모든 칸을 보내고 바뀐 칸만 저장한다. 응답은 계정 상세와 같다.

    이메일·비밀번호는 바꾸지 않는다. 사용을 끄면 그 계정의 로그인이 바로 끝난다.

    - 400 VALIDATION_ERROR: 형식이 틀림, 빠진 칸, 이메일·비밀번호를 보냄,
      롤에 맞지 않는 센터·계정 관리 권한
    - 403 ACCOUNT_MANAGER_REQUIRED: 계정 관리 권한이 없음 (병원 담당자는 ADMIN_REQUIRED)
    - 404 ACCOUNT_NOT_FOUND: 없는 계정
    - 404 CENTER_NOT_FOUND: 새로 고른 센터가 없음
    - 422 CENTER_NOT_OPERATING: 새로 고른 센터가 운영하지 않음
    - 422 OWN_ACCOUNT_CHANGE_NOT_ALLOWED: 내 계정의 롤·계정 관리 권한·사용 여부를 바꿈
    """
    return ok(await service.update_account(account_id, request, current_account, client))


@router.put(
    "/{accountId}/status",
    response_model=ApiResponse[AccountDetailResponse],
    status_code=status.HTTP_200_OK,
    summary="계정 사용 여부 바꾸기",
)
async def update_account_status(
    account_id: Annotated[int, Path(alias="accountId", description="계정 번호")],
    request: AccountStatusUpdateRequest,
    current_account: Annotated[CurrentAccount, Depends(get_current_account_manager)],
    client: Annotated[ClientInfo, Depends(get_client_info)],
    service: Annotated[AccountService, Depends(get_account_service)],
) -> ApiResponse[AccountDetailResponse]:
    """목록의 사용 여부 토글. 계정 관리자만 쓴다. 응답은 계정 상세와 같다.

    사용을 끄면 그 계정의 로그인이 바로 끝난다.

    - 403 ACCOUNT_MANAGER_REQUIRED: 계정 관리 권한이 없음 (병원 담당자는 ADMIN_REQUIRED)
    - 404 ACCOUNT_NOT_FOUND: 없는 계정
    - 422 OWN_ACCOUNT_CHANGE_NOT_ALLOWED: 내 계정의 사용 여부를 바꿈
    """
    return ok(await service.update_account_status(account_id, request, current_account, client))


@router.put(
    "/{accountId}/password",
    response_model=ApiResponse[AccountDetailResponse],
    status_code=status.HTTP_200_OK,
    summary="계정 비밀번호 초기화",
)
async def reset_account_password(
    account_id: Annotated[int, Path(alias="accountId", description="계정 번호")],
    request: AccountPasswordResetRequest,
    current_account: Annotated[CurrentAccount, Depends(get_current_account_manager)],
    client: Annotated[ClientInfo, Depends(get_client_info)],
    settings: Annotated[Settings, Depends(get_settings)],
    service: Annotated[AccountService, Depends(get_account_service)],
) -> ApiResponse[AccountDetailResponse]:
    """계정 관리자만 쓴다. 응답은 계정 상세와 같다.

    화면이 무작위 비밀번호를 만들어 보낸다. 그 계정은 다음 로그인 때 비밀번호를 바꿔야 하고,
    지금 로그인은 바로 끝난다. 로그인 잠금은 풀지 않는다. 내 비밀번호는 비밀번호 변경으로 바꾼다.

    - 400 VALIDATION_ERROR: 형식이 틀림, 비밀번호 규칙 위반
    - 403 ACCOUNT_MANAGER_REQUIRED: 계정 관리 권한이 없음 (병원 담당자는 ADMIN_REQUIRED)
    - 404 ACCOUNT_NOT_FOUND: 없는 계정
    - 422 OWN_ACCOUNT_CHANGE_NOT_ALLOWED: 내 계정
    """
    return ok(
        await service.reset_password(
            account_id,
            request,
            current_account,
            client,
            history_count=settings.password_history_count,
        )
    )


@router.delete(
    "/{accountId}/totp",
    response_model=None,
    status_code=status.HTTP_204_NO_CONTENT,
    summary="계정 2차 인증 재설정",
)
async def reset_account_totp(
    account_id: Annotated[int, Path(alias="accountId", description="계정 번호")],
    current_account: Annotated[CurrentAccount, Depends(get_current_account_manager)],
    client: Annotated[ClientInfo, Depends(get_client_info)],
    service: Annotated[AccountService, Depends(get_account_service)],
) -> None:
    """계정 관리자만 쓴다. 2차 인증을 잃어버린 계정의 등록을 지운다.

    그 계정의 지금 로그인은 바로 끝난다. 관리자는 다음 로그인 때 다시 등록해야 하고,
    병원 담당자는 등록하지 않은 상태가 된다. 등록하지 않은 계정이어도 204 다 (바꾸는 것 없음).

    - 403 ACCOUNT_MANAGER_REQUIRED: 계정 관리 권한이 없음 (병원 담당자는 ADMIN_REQUIRED)
    - 404 ACCOUNT_NOT_FOUND: 없는 계정
    - 422 OWN_ACCOUNT_CHANGE_NOT_ALLOWED: 내 계정
    """
    await service.reset_totp(account_id, current_account, client)


@router.delete(
    "/{accountId}/lock",
    response_model=None,
    status_code=status.HTTP_204_NO_CONTENT,
    summary="계정 로그인 잠금 풀기",
)
async def unlock_account(
    account_id: Annotated[int, Path(alias="accountId", description="계정 번호")],
    current_account: Annotated[CurrentAccount, Depends(get_current_account_manager)],
    client: Annotated[ClientInfo, Depends(get_client_info)],
    service: Annotated[AccountService, Depends(get_account_service)],
) -> None:
    """계정 관리자만 쓴다. 로그인 실패 잠금과 미사용 차단을 함께 푼다. 사용 중지는 풀지 않는다.

    잠겨 있지 않아도 204 다.

    - 403 ACCOUNT_MANAGER_REQUIRED: 계정 관리 권한이 없음 (병원 담당자는 ADMIN_REQUIRED)
    - 404 ACCOUNT_NOT_FOUND: 없는 계정
    """
    await service.unlock_account(account_id, current_account, client)
