"""계정 테스트 데이터."""

from datetime import UTC, datetime
from itertools import count
from uuid import uuid4

from app.accounts.schemas import SessionAccount
from app.db.models import Account, CheckupCenter
from app.enums.accounts import AccessService, AccountRole
from app.lib.encryption import encrypt_text
from app.lib.totp import generate_totp_secret
from tests.totp_test_keys import TEST_TOTP_ENCRYPTION_KEY

_sequence = count(1)

# 테스트에서 쓰는 비밀번호와 그 bcrypt 해시 (rounds=4). 테스트마다 해시를 새로 만들지 않는다.
PASSWORD = "Password1!"  # pragma: allowlist secret (테스트 전용 값)
PASSWORD_HASH = (
    "$2b$04$LeShabqvLWm5ac7wv090i./Q3udNE9hvVkDHJpoZgfJ3pfh5cvzeW"  # pragma: allowlist secret
)
# 2차 인증을 등록한 계정의 비밀값. 시험을 돌릴 때마다 새로 만든다.
TOTP_SECRET = generate_totp_secret()


async def create_account(
    *,
    email: str | None = None,
    account_role: AccountRole = AccountRole.ADMIN,
    center_id: int | None = None,
    is_active: bool = True,
    is_account_manager: bool = False,
    is_password_change_required: bool = False,
    refresh_token_hash: str = "",
    refresh_token_expires_at: datetime | None = None,
    is_totp_registered: bool | None = None,
) -> Account:
    """DB 에 저장한다 (통합 테스트용). 이메일을 주지 않으면 겹치지 않는 주소를 붙인다.

    is_totp_registered: 주지 않으면 관리자는 2차 인증을 등록한 상태(비밀값 TOTP_SECRET),
    병원 담당자는 등록하지 않은 상태로 만든다. 관리자는 등록해야 API 를 쓸 수 있기 때문이다.
    """
    if is_totp_registered is None:
        is_totp_registered = account_role == AccountRole.ADMIN
    return await Account.create(
        user_key=str(uuid4()),
        email=email or f"account{next(_sequence)}@kindoc.care",
        password_hash=PASSWORD_HASH,
        name="홍길동",
        account_role=account_role,
        access_service=AccessService.PATHWAY,
        center_id=center_id,
        is_active=is_active,
        is_account_manager=is_account_manager,
        is_password_change_required=is_password_change_required,
        refresh_token_hash=refresh_token_hash,
        refresh_token_expires_at=refresh_token_expires_at,
        totp_secret_encrypted=(
            encrypt_text(TOTP_SECRET, TEST_TOTP_ENCRYPTION_KEY) if is_totp_registered else None
        ),
        totp_registered_at=datetime.now(UTC) if is_totp_registered else None,
    )


def build_account(
    *,
    id: int = 1,
    user_key: str = "0b8f5c1e-3f6a-4d2b-9c7e-1a2b3c4d5e6f",
    email: str = "kim@kindoc.care",
    name: str = "홍길동",
    phone_number: str = "",
    account_role: AccountRole = AccountRole.ADMIN,
    center: CheckupCenter | None = None,
    is_active: bool = True,
    is_account_manager: bool = False,
    is_password_change_required: bool = False,
    refresh_token_hash: str = "",
    refresh_token_expires_at: datetime | None = None,
    totp_registered_at: datetime | None = None,
) -> Account:
    """DB 에 저장하지 않은 모델 객체 (단위 테스트용). 소속 센터를 함께 조회한 상태로 만든다."""
    now = datetime.now(UTC)
    account = Account(
        id=id,
        user_key=user_key,
        email=email,
        password_hash=PASSWORD_HASH,
        name=name,
        phone_number=phone_number,
        account_role=account_role,
        access_service=AccessService.PATHWAY,
        center_id=center.id if center is not None else None,
        is_active=is_active,
        is_account_manager=is_account_manager,
        is_password_change_required=is_password_change_required,
        refresh_token_hash=refresh_token_hash,
        refresh_token_expires_at=refresh_token_expires_at,
        totp_registered_at=totp_registered_at,
        created_at=now,
        updated_at=now,
    )
    # DB 없이 만든 객체에는 함께 조회한 센터가 없어 따로 넣는다.
    account.center = center
    return account


def build_session_account(
    *,
    id: int = 5,
    user_key: str = "0b8f5c1e-3f6a-4d2b-9c7e-1a2b3c4d5e6f",
    account_role: AccountRole = AccountRole.USER,
    center_id: int | None = 7,
    is_active: bool = True,
    is_account_manager: bool = False,
    is_password_change_required: bool = False,
    refresh_token_hash: str = "a" * 64,
    is_inactive: bool = False,
    is_totp_registered: bool = False,
    is_totp_setup_required: bool = False,
) -> SessionAccount:
    """계정 서비스가 돌려주는 토큰 계정 (단위 테스트용)."""
    return SessionAccount(
        id=id,
        user_key=user_key,
        name="김담당",
        account_role=account_role,
        center_id=center_id,
        is_active=is_active,
        is_account_manager=is_account_manager,
        is_password_change_required=is_password_change_required,
        refresh_token_hash=refresh_token_hash,
        is_totp_registered=is_totp_registered,
        is_totp_setup_required=is_totp_setup_required,
        is_inactive=is_inactive,
    )
