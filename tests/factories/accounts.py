"""계정 테스트 데이터."""

from datetime import UTC, datetime
from itertools import count

from app.db.models import Account
from app.enums.accounts import AccountStatus, AccountType

_sequence = count(1)
# 비밀번호 "Password1!" 의 bcrypt 해시 (rounds=4). 테스트마다 해시를 새로 만들지 않는다.
PASSWORD = "Password1!"  # pragma: allowlist secret (테스트 전용 값)
# 영문만 있어 비밀번호 작성 규칙에 맞지 않는 값
WEAK_PASSWORD = "onlyletters"  # pragma: allowlist secret (테스트 전용 값)
PASSWORD_HASH = (
    "$2b$04$TpZa2Us5.Sg2SK/Q2g/Iy./e7vRVhYxKT5pxTKv5Ys2n2VbmHPCqC"  # pragma: allowlist secret
)


async def create_account(
    *,
    email: str | None = None,
    account_type: AccountType = AccountType.USER,
    center_id: int | None = 1,
    status: AccountStatus = AccountStatus.ACTIVE,
) -> Account:
    """DB 에 저장한다 (통합 테스트용). 이메일을 주지 않으면 겹치지 않는 주소를 붙인다."""
    return await Account.create(
        email=email or f"user{next(_sequence)}@example.com",
        name="홍길동",
        account_type=account_type,
        center_id=center_id if account_type == AccountType.USER else None,
        status=status,
        password_hash=PASSWORD_HASH,
        password_changed_at=datetime.now(UTC),
    )


def build_account(
    *,
    id: int = 1,
    email: str = "user@example.com",
    account_type: AccountType = AccountType.USER,
    center_id: int | None = 1,
) -> Account:
    """DB 에 저장하지 않은 모델 객체 (단위 테스트용)."""
    now = datetime.now(UTC)
    return Account(
        id=id,
        email=email,
        name="홍길동",
        account_type=account_type,
        center_id=center_id,
        status=AccountStatus.ACTIVE,
        password_hash=PASSWORD_HASH,
        password_change_required=False,
        password_changed_at=now,
        created_at=now,
        updated_at=now,
    )
