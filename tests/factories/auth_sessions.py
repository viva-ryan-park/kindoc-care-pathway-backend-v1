"""로그인 세션 테스트 데이터."""

from datetime import UTC, datetime, timedelta

from app.db.models import Account, AuthSession
from app.enums.auth_sessions import SessionRevokeReason
from app.lib.tokens import generate_refresh_token, hash_token


async def create_auth_session(
    account: Account,
    *,
    refresh_token: str | None = None,
    expires_at: datetime | None = None,
    revoked_at: datetime | None = None,
) -> AuthSession:
    """DB 에 저장한다 (통합 테스트용)."""
    return await AuthSession.create(
        account=account,
        refresh_token_hash=hash_token(refresh_token or generate_refresh_token()),
        expires_at=expires_at or datetime.now(UTC) + timedelta(hours=3),
        revoked_at=revoked_at,
    )


def build_auth_session(
    account: Account,
    *,
    id: int = 1,
    refresh_token: str | None = None,
    expires_at: datetime | None = None,
    revoked_at: datetime | None = None,
    revoked_reason: SessionRevokeReason | None = None,
) -> AuthSession:
    """DB 에 저장하지 않은 모델 객체 (단위 테스트용)."""
    now = datetime.now(UTC)
    session = AuthSession(
        id=id,
        refresh_token_hash=hash_token(refresh_token or generate_refresh_token()),
        expires_at=expires_at or now + timedelta(hours=3),
        revoked_at=revoked_at,
        revoked_reason=revoked_reason,
        created_at=now,
        updated_at=now,
    )
    # select_related 로 조인해 읽어 온 것처럼 계정을 붙인다. 저장하지 않은 계정은 Tortoise 가
    # 관계 필드에 넣지 못하게 막으므로(Model.__setattr__ 검사) 그 검사를 거치지 않고 넣는다.
    object.__setattr__(session, "account_id", account.id)
    object.__setattr__(session, "account", account)
    return session
