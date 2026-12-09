"""AuthSessionRepository 통합 테스트 — 조건부 갱신과 폐기가 실제 MySQL 에서 동작하는지 본다."""

from datetime import UTC, datetime

import pytest
from fastapi import FastAPI

from app.auth_sessions.repository import AuthSessionRepository
from app.db.models import AuthSession
from app.enums.auth_sessions import SessionRevokeReason
from app.lib.tokens import hash_token
from tests.factories.accounts import create_account
from tests.factories.auth_sessions import create_auth_session


@pytest.fixture
def repository(app: FastAPI) -> AuthSessionRepository:
    return AuthSessionRepository()


async def test_update_refresh_token_hash_current_hash_moves_to_previous(
    repository: AuthSessionRepository,
) -> None:
    session = await create_auth_session(await create_account(), refresh_token="old")

    is_updated = await repository.update_refresh_token_hash(
        session.id, hash_token("old"), hash_token("new")
    )

    assert is_updated
    saved = await AuthSession.get(id=session.id)
    assert saved.refresh_token_hash == hash_token("new")
    assert saved.previous_refresh_token_hash == hash_token("old")
    found = await repository.get_auth_session_by_previous_refresh_token_hash(hash_token("old"))
    assert found is not None
    assert found.id == session.id


async def test_update_refresh_token_hash_stale_hash_changes_nothing(
    repository: AuthSessionRepository,
) -> None:
    session = await create_auth_session(await create_account(), refresh_token="current")

    is_updated = await repository.update_refresh_token_hash(
        session.id, hash_token("stale"), hash_token("new")
    )

    assert not is_updated
    saved = await AuthSession.get(id=session.id)
    assert saved.refresh_token_hash == hash_token("current")


async def test_update_revoked_keeps_first_revoke_reason(repository: AuthSessionRepository) -> None:
    session = await create_auth_session(await create_account())

    await repository.update_revoked(session.id, datetime.now(UTC), SessionRevokeReason.LOGOUT)
    await repository.update_revoked(
        session.id, datetime.now(UTC), SessionRevokeReason.REUSE_DETECTED
    )

    saved = await AuthSession.get(id=session.id)
    assert saved.revoked_reason == SessionRevokeReason.LOGOUT


async def test_get_auth_session_with_account_joins_account(
    repository: AuthSessionRepository,
) -> None:
    account = await create_account(email="user@example.com")
    session = await create_auth_session(account)

    found = await repository.get_auth_session_with_account(session.id)

    assert found is not None
    assert found.account.email == "user@example.com"
