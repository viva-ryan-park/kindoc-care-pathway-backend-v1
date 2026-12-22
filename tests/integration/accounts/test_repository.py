"""AccountRepository 통합 테스트 — 실제 MySQL 에서 저장과 고유 제약을 본다."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from tortoise import Tortoise
from tortoise.exceptions import IntegrityError

from app.accounts.repository import AccountRepository
from app.accounts.schemas import (
    AccountCreateData,
    AccountListQuery,
    AccountLoginBlockFilter,
    AccountLoginRecord,
    PasswordUpdateData,
    TotpRegistrationData,
)
from app.db.models import Account, PasswordHistory
from app.enums.accounts import AccessService, AccountRole
from tests.factories.accounts import PASSWORD_HASH, create_account
from tests.factories.checkup_centers import create_checkup_center


@pytest.fixture
def repository(app: FastAPI) -> AccountRepository:
    # app fixture 가 DB 연결 풀을 열어 둔다.
    return AccountRepository()


def _create_data(
    email: str,
    user_key: str = "0b8f5c1e-3f6a-4d2b-9c7e-1a2b3c4d5e6f",
    center_id: int | None = None,
    is_account_manager: bool = False,
) -> AccountCreateData:
    return AccountCreateData(
        user_key=user_key,
        email=email,
        password_hash=PASSWORD_HASH,
        name="김담당",
        phone_number="010-1234-5678",
        account_role=AccountRole.USER,
        access_service=AccessService.PATHWAY,
        center_id=center_id,
        is_active=True,
        is_account_manager=is_account_manager,
        is_password_change_required=True,
    )


async def test_create_account_valid_data_saves_all_fields(repository: AccountRepository) -> None:
    center = await create_checkup_center()

    account = await repository.create_account(_create_data("kim@kindoc.care", center_id=center.id))

    saved = await Account.get(id=account.id)
    assert saved.user_key == "0b8f5c1e-3f6a-4d2b-9c7e-1a2b3c4d5e6f"
    assert (saved.email, saved.password_hash, saved.name) == (
        "kim@kindoc.care",
        PASSWORD_HASH,
        "김담당",
    )
    assert (saved.phone_number, saved.account_role, saved.center_id) == (
        "010-1234-5678",
        AccountRole.USER,
        center.id,
    )
    assert saved.is_active is True
    assert saved.is_account_manager is False
    assert saved.access_service == AccessService.PATHWAY
    assert saved.is_password_change_required is True
    assert saved.refresh_token_hash == ""
    assert saved.refresh_token_expires_at is None
    assert saved.last_visit_at is None


async def test_create_account_account_manager_saves_account_manager(
    repository: AccountRepository,
) -> None:
    account = await repository.create_account(
        _create_data("kim@kindoc.care", is_account_manager=True)
    )

    saved = await Account.get(id=account.id)
    assert saved.is_account_manager is True


async def test_create_account_returns_account_with_center(repository: AccountRepository) -> None:
    center = await create_checkup_center(name_kor="KMI 강남")

    account = await repository.create_account(_create_data("kim@kindoc.care", center_id=center.id))

    # 응답에 쓰도록 소속 센터를 함께 가져온다.
    assert account.center is not None
    assert (account.center.id, account.center.name_kor) == (center.id, "KMI 강남")


async def test_create_account_no_center_returns_null_center(repository: AccountRepository) -> None:
    account = await repository.create_account(_create_data("kim@kindoc.care"))

    assert account.center is None


async def test_get_account_returns_account_with_center(repository: AccountRepository) -> None:
    center = await create_checkup_center(name_kor="KMI 강남")
    created = await create_account(center_id=center.id)

    account = await repository.get_account(created.id)

    assert account is not None
    assert account.center is not None
    assert account.center.name_kor == "KMI 강남"


async def test_get_account_no_center_returns_null_center(repository: AccountRepository) -> None:
    created = await create_account()

    account = await repository.get_account(created.id)

    assert account is not None
    assert account.center is None


async def test_create_account_email_differs_only_in_case_raises_integrity_error(
    repository: AccountRepository,
) -> None:
    # DB 정렬 규칙이 대소문자를 구분하지 않아 대소문자만 다른 주소도 같은 주소로 본다.
    await create_account(email="kim@kindoc.care")

    with pytest.raises(IntegrityError):
        await repository.create_account(_create_data("Kim@kindoc.care"))


async def test_create_account_duplicated_user_key_raises_integrity_error(
    repository: AccountRepository,
) -> None:
    await repository.create_account(_create_data("kim@kindoc.care", user_key="same-key"))

    with pytest.raises(IntegrityError):
        await repository.create_account(_create_data("lee@kindoc.care", user_key="same-key"))


async def test_get_account_by_email_differs_only_in_case_returns_account(
    repository: AccountRepository,
) -> None:
    created = await create_account(email="kim@kindoc.care")

    account = await repository.get_account_by_email("Kim@kindoc.care")

    assert account is not None
    assert account.id == created.id


async def test_get_account_by_email_unknown_email_returns_none(
    repository: AccountRepository,
) -> None:
    await create_account(email="kim@kindoc.care")

    assert await repository.get_account_by_email("lee@kindoc.care") is None


async def test_update_login_valid_record_saves_only_that_account(
    repository: AccountRepository,
) -> None:
    target = await create_account()
    other = await create_account()
    visited_at = datetime(2026, 12, 11, 6, 0, tzinfo=UTC)

    await repository.update_login(
        target.id,
        AccountLoginRecord(
            refresh_token_hash="a" * 64,
            refresh_token_expires_at=visited_at + timedelta(hours=1),
            visited_at=visited_at,
            ip_address="2001:db8::1",
            user_agent="Mozilla/5.0",
        ),
    )

    saved = await Account.get(id=target.id)
    assert saved.refresh_token_hash == "a" * 64
    assert saved.refresh_token_expires_at == visited_at + timedelta(hours=1)
    assert saved.last_visit_at == visited_at
    assert (saved.last_visit_ip_address, saved.last_visit_user_agent) == (
        "2001:db8::1",
        "Mozilla/5.0",
    )
    assert saved.logged_in_at is not None
    untouched = await Account.get(id=other.id)
    assert (untouched.refresh_token_hash, untouched.last_visit_at) == ("", None)
    assert untouched.logged_in_at is None


async def test_get_account_by_user_key_known_key_returns_account(
    repository: AccountRepository,
) -> None:
    created = await create_account()

    account = await repository.get_account_by_user_key(created.user_key)

    assert account is not None
    assert account.id == created.id


async def test_get_account_by_user_key_unknown_key_returns_none(
    repository: AccountRepository,
) -> None:
    await create_account()

    assert await repository.get_account_by_user_key("unknown") is None


async def test_update_refresh_token_current_hash_matches_replaces_and_returns_true(
    repository: AccountRepository,
) -> None:
    account = await create_account(refresh_token_hash="a" * 64)
    other = await create_account(refresh_token_hash="a" * 64)
    expires_at = datetime(2026, 12, 11, 9, 0, tzinfo=UTC)

    is_replaced = await repository.update_refresh_token(
        account.id, current_hash="a" * 64, new_hash="b" * 64, new_expires_at=expires_at
    )

    assert is_replaced is True
    saved = await Account.get(id=account.id)
    assert (saved.refresh_token_hash, saved.refresh_token_expires_at) == ("b" * 64, expires_at)
    assert (await Account.get(id=other.id)).refresh_token_hash == "a" * 64


async def test_update_refresh_token_current_hash_changed_keeps_and_returns_false(
    repository: AccountRepository,
) -> None:
    # 다른 요청이 먼저 해시를 바꿨다.
    account = await create_account(refresh_token_hash="c" * 64)

    is_replaced = await repository.update_refresh_token(
        account.id,
        current_hash="a" * 64,
        new_hash="b" * 64,
        new_expires_at=datetime(2026, 12, 11, 9, 0, tzinfo=UTC),
    )

    assert is_replaced is False
    saved = await Account.get(id=account.id)
    assert (saved.refresh_token_hash, saved.refresh_token_expires_at) == ("c" * 64, None)


async def test_update_last_visit_valid_values_saves_only_visit_fields(
    repository: AccountRepository,
) -> None:
    account = await create_account(refresh_token_hash="a" * 64)
    other = await create_account()
    created = await Account.get(id=account.id)
    visited_at = datetime(2026, 12, 11, 6, 0, tzinfo=UTC)

    await repository.update_last_visit(
        account.id, visited_at=visited_at, ip_address="203.0.113.7", user_agent="Mozilla/5.0"
    )

    saved = await Account.get(id=account.id)
    assert (saved.last_visit_at, saved.last_visit_ip_address, saved.last_visit_user_agent) == (
        visited_at,
        "203.0.113.7",
        "Mozilla/5.0",
    )
    # 접속 기록은 계정 정보를 고친 것이 아니다.
    assert saved.updated_at == created.updated_at
    assert saved.refresh_token_hash == "a" * 64
    assert (await Account.get(id=other.id)).last_visit_at is None


async def test_clear_refresh_token_empties_only_that_account(
    repository: AccountRepository,
) -> None:
    expires_at = datetime(2026, 12, 11, 9, 0, tzinfo=UTC)
    account = await create_account(refresh_token_hash="a" * 64, refresh_token_expires_at=expires_at)
    other = await create_account(refresh_token_hash="b" * 64, refresh_token_expires_at=expires_at)

    await repository.clear_refresh_token(account.id)

    saved = await Account.get(id=account.id)
    assert (saved.refresh_token_hash, saved.refresh_token_expires_at) == ("", None)
    untouched = await Account.get(id=other.id)
    assert (untouched.refresh_token_hash, untouched.refresh_token_expires_at) == (
        "b" * 64,
        expires_at,
    )


async def test_get_account_known_id_returns_account(repository: AccountRepository) -> None:
    account = await create_account()
    await create_account()

    found = await repository.get_account(account.id)

    assert found is not None
    assert found.id == account.id


async def test_get_account_unknown_id_returns_none(repository: AccountRepository) -> None:
    assert await repository.get_account(999_999) is None


async def test_update_password_saves_hash_and_token_and_clears_change_required(
    repository: AccountRepository,
) -> None:
    account = await create_account(is_password_change_required=True, refresh_token_hash="a" * 64)
    # 만든 시각을 과거로 돌려 updated_at 이 바뀌는지 본다.
    created_at = datetime(2026, 1, 1, tzinfo=UTC)
    await Account.filter(id=account.id).update(updated_at=created_at)
    expires_at = datetime(2026, 12, 14, 3, 0, tzinfo=UTC)

    await repository.update_password(
        account.id,
        PasswordUpdateData(
            password_hash="new-hash",  # pragma: allowlist secret
            refresh_token_hash="b" * 64,
            refresh_token_expires_at=expires_at,
        ),
    )

    saved = await Account.get(id=account.id)
    assert saved.password_hash == "new-hash"  # pragma: allowlist secret
    assert saved.is_password_change_required is False
    assert (saved.refresh_token_hash, saved.refresh_token_expires_at) == ("b" * 64, expires_at)
    assert saved.updated_at > created_at


async def test_find_password_history_hashes_returns_newest_first_up_to_limit(
    repository: AccountRepository,
) -> None:
    account = await create_account()
    other = await create_account()
    for password_hash in ("hash-1", "hash-2", "hash-3"):
        await repository.create_password_history(account.id, password_hash)
    await repository.create_password_history(other.id, "other-hash")

    hashes = await repository.find_password_history_hashes(account.id, limit=2)

    assert hashes == ["hash-3", "hash-2"]


async def test_find_password_history_hashes_zero_limit_returns_empty(
    repository: AccountRepository,
) -> None:
    account = await create_account()
    await repository.create_password_history(account.id, "hash-1")

    assert await repository.find_password_history_hashes(account.id, limit=0) == []


async def test_delete_old_password_histories_keeps_newest_of_account_only(
    repository: AccountRepository,
) -> None:
    account = await create_account()
    other = await create_account()
    for password_hash in ("hash-1", "hash-2", "hash-3"):
        await repository.create_password_history(account.id, password_hash)
    await repository.create_password_history(other.id, "other-hash")

    await repository.delete_old_password_histories(account.id, keep_count=2)

    remaining = await PasswordHistory.all().order_by("id")
    assert [history.password_hash for history in remaining] == ["hash-2", "hash-3", "other-hash"]


async def test_delete_old_password_histories_zero_keep_deletes_all_of_account(
    repository: AccountRepository,
) -> None:
    account = await create_account()
    other = await create_account()
    await repository.create_password_history(account.id, "hash-1")
    await repository.create_password_history(other.id, "other-hash")

    await repository.delete_old_password_histories(account.id, keep_count=0)

    remaining = await PasswordHistory.all()
    assert [history.password_hash for history in remaining] == ["other-hash"]


async def test_delete_account_with_password_history_raises_integrity_error(
    repository: AccountRepository,
) -> None:
    # 이력이 있는 계정은 지울 수 없다 (RESTRICT).
    account = await create_account()
    await repository.create_password_history(account.id, "hash-1")

    with pytest.raises(IntegrityError):
        await account.delete()


async def test_create_account_unknown_center_raises_integrity_error(
    repository: AccountRepository,
) -> None:
    # 계정의 소속 센터는 외래키다 (0009 마이그레이션).
    with pytest.raises(IntegrityError):
        await repository.create_account(_create_data("kim@kindoc.care", center_id=999_999))


async def test_delete_center_with_account_raises_integrity_error() -> None:
    # 담당자가 있는 센터는 지울 수 없다 (RESTRICT).
    center = await create_checkup_center()
    await create_account(account_role=AccountRole.USER, center_id=center.id)

    with pytest.raises(IntegrityError):
        await center.delete()


def _list_query(page: int = 1, size: int = 50) -> AccountListQuery:
    return AccountListQuery.model_validate({"page": page, "size": size}, by_name=True)


async def test_find_accounts_paged_no_filter_returns_all_in_creation_order(
    repository: AccountRepository,
) -> None:
    center = await create_checkup_center(name_kor="KMI 강남")
    first = await create_account(account_role=AccountRole.USER, center_id=center.id)
    second = await create_account()
    third = await create_account(is_active=False)

    page = await repository.find_accounts_paged(_list_query())

    assert [account.id for account in page.items] == [first.id, second.id, third.id]
    assert page.total == 3
    # 응답에 쓰는 소속 센터를 함께 가져온다.
    assert page.items[0].center is not None
    assert page.items[0].center.name_kor == "KMI 강남"


async def test_find_accounts_paged_page_returns_that_page(repository: AccountRepository) -> None:
    accounts = [await create_account() for _ in range(3)]

    page = await repository.find_accounts_paged(_list_query(page=2, size=2))

    assert [account.id for account in page.items] == [accounts[2].id]
    assert (page.total, page.pages) == (3, 2)


async def test_find_accounts_paged_search_matches_name_or_center_name(
    repository: AccountRepository,
) -> None:
    gangnam = await create_checkup_center(name_kor="KMI 강남")
    busan = await create_checkup_center(name_kor="부산센터")
    by_center = await create_account(account_role=AccountRole.USER, center_id=gangnam.id)
    by_name = await create_account()
    await Account.filter(id=by_name.id).update(name="강남구")
    await create_account(account_role=AccountRole.USER, center_id=busan.id)

    page = await repository.find_accounts_paged(_list_query(), search="강남")

    assert [account.id for account in page.items] == [by_center.id, by_name.id]


async def test_find_accounts_paged_filters_return_matching_only(
    repository: AccountRepository,
) -> None:
    center = await create_checkup_center()
    other_center = await create_checkup_center()
    target = await create_account(account_role=AccountRole.USER, center_id=center.id)
    await create_account(account_role=AccountRole.USER, center_id=center.id, is_active=False)
    await create_account(account_role=AccountRole.USER, center_id=other_center.id)
    await create_account(account_role=AccountRole.ADMIN)

    page = await repository.find_accounts_paged(
        _list_query(), center_id=center.id, account_role=AccountRole.USER, is_active=True
    )

    assert [account.id for account in page.items] == [target.id]


async def test_find_accounts_paged_account_role_filter_returns_that_type(
    repository: AccountRepository,
) -> None:
    center = await create_checkup_center()
    admin = await create_account(account_role=AccountRole.ADMIN)
    await create_account(account_role=AccountRole.USER, center_id=center.id)

    page = await repository.find_accounts_paged(_list_query(), account_role=AccountRole.ADMIN)

    assert [account.id for account in page.items] == [admin.id]


async def test_find_accounts_paged_is_active_filter_returns_stopped(
    repository: AccountRepository,
) -> None:
    await create_account()
    stopped = await create_account(is_active=False)

    page = await repository.find_accounts_paged(_list_query(), is_active=False)

    assert [account.id for account in page.items] == [stopped.id]


async def test_find_accounts_paged_access_service_filter_returns_that_service(
    repository: AccountRepository,
) -> None:
    pathway = await create_account()
    other = await create_account()
    # 지금 열거형에는 값이 하나뿐이라, 다른 서비스 계정은 SQL 로 값을 바꿔 만든다.
    await Tortoise.get_connection("default").execute_query(
        "UPDATE accounts SET access_service = 'OTHER' WHERE id = %s", [other.id]
    )

    page = await repository.find_accounts_paged(_list_query(), access_service=AccessService.PATHWAY)

    assert [account.id for account in page.items] == [pathway.id]


async def test_update_account_changes_saves_only_those_fields(
    repository: AccountRepository,
) -> None:
    account = await create_account(
        email="kim@kindoc.care",
        refresh_token_hash="a" * 64,
        refresh_token_expires_at=datetime(2026, 12, 31, tzinfo=UTC),
    )
    other = await create_account(email="lee@kindoc.care")
    loaded = await Account.get(id=account.id)
    # 읽어 둔 뒤 다른 곳(로그인)이 리프레시 토큰을 바꿨다.
    await Account.filter(id=account.id).update(refresh_token_hash="b" * 64)

    await repository.update_account(loaded, {"name": "김새이름", "is_active": False})

    saved = await Account.get(id=account.id)
    assert (saved.name, saved.is_active) == ("김새이름", False)
    assert saved.refresh_token_hash == "b" * 64
    assert saved.updated_at > account.updated_at
    assert (await Account.get(id=other.id)).name == "홍길동"


async def test_reset_password_requires_change_and_ends_login_of_that_account(
    repository: AccountRepository,
) -> None:
    account = await create_account(
        email="kim@kindoc.care",
        refresh_token_hash="a" * 64,
        refresh_token_expires_at=datetime(2026, 12, 31, tzinfo=UTC),
    )
    other = await create_account(email="lee@kindoc.care", refresh_token_hash="b" * 64)

    await repository.reset_password(account.id, "new-hash", is_password_change_required=True)

    saved = await Account.get(id=account.id)
    assert saved.password_hash == "new-hash"  # pragma: allowlist secret (테스트 전용 값)
    assert saved.is_password_change_required is True
    assert (saved.refresh_token_hash, saved.refresh_token_expires_at) == ("", None)
    assert saved.updated_at > account.updated_at
    other_saved = await Account.get(id=other.id)
    assert (other_saved.password_hash, other_saved.refresh_token_hash) == (
        other.password_hash,
        "b" * 64,
    )


async def test_update_inactivity_released_at_saves_only_that_account_and_keeps_updated_at(
    repository: AccountRepository,
) -> None:
    account = await create_account(email="kim@kindoc.care")
    other = await create_account(email="lee@kindoc.care")
    released_at = datetime(2026, 12, 15, 6, 0, tzinfo=UTC)

    await repository.update_inactivity_released_at(account.id, released_at)

    saved = await Account.get(id=account.id)
    assert saved.inactivity_released_at == released_at
    assert saved.updated_at == account.updated_at
    assert (await Account.get(id=other.id)).inactivity_released_at is None


async def test_reset_password_without_change_required_saves_false(
    repository: AccountRepository,
) -> None:
    account = await create_account(email="kim@kindoc.care", is_password_change_required=True)

    await repository.reset_password(account.id, "new-hash", is_password_change_required=False)

    assert (await Account.get(id=account.id)).is_password_change_required is False


async def test_find_accounts_paged_account_manager_filter_returns_matching(
    repository: AccountRepository,
) -> None:
    manager = await create_account(is_account_manager=True)
    plain = await create_account(is_account_manager=False)

    managers = await repository.find_accounts_paged(_list_query(), is_account_manager=True)
    others = await repository.find_accounts_paged(_list_query(), is_account_manager=False)

    assert [account.id for account in managers.items] == [manager.id]
    assert [account.id for account in others.items] == [plain.id]


_CUTOFF = datetime(2026, 9, 1, tzinfo=UTC)


async def _account_with_moments(
    email: str,
    *,
    created_at: datetime,
    last_visit_at: datetime | None = None,
    released_at: datetime | None = None,
) -> Account:
    account = await create_account(email=email)
    await Account.filter(id=account.id).update(
        created_at=created_at, last_visit_at=last_visit_at, inactivity_released_at=released_at
    )
    return account


async def _login_block_accounts() -> dict[str, Account]:
    """막힘 조건을 보는 계정들. 기준 시각은 _CUTOFF 다."""
    before = _CUTOFF - timedelta(days=1)
    after = _CUTOFF + timedelta(days=1)
    return {
        # 실패 잠금만 (이메일 대소문자가 잠금 목록과 다르다)
        "locked": await _account_with_moments("Kim@kindoc.care", created_at=after),
        # 한 번도 접속하지 않았고 만든 지 오래됐다
        "never_visited": await _account_with_moments("a@kindoc.care", created_at=before),
        # 마지막 접속이 오래됐다
        "old_visit": await _account_with_moments(
            "b@kindoc.care", created_at=before, last_visit_at=before
        ),
        # 오래됐지만 최근 접속했다
        "recent_visit": await _account_with_moments(
            "c@kindoc.care", created_at=before, last_visit_at=after
        ),
        # 오래됐지만 최근 차단을 풀었다
        "recent_release": await _account_with_moments(
            "d@kindoc.care", created_at=before, last_visit_at=before, released_at=after
        ),
        # 차단을 푼 것도 오래됐다
        "old_release": await _account_with_moments(
            "e@kindoc.care", created_at=before, last_visit_at=before, released_at=before
        ),
        # 최근에 만들었다
        "new": await _account_with_moments("f@kindoc.care", created_at=after),
    }


@pytest.mark.parametrize(
    ("is_blocked", "expected"),
    [
        (True, ["locked", "never_visited", "old_visit", "old_release"]),
        (False, ["recent_visit", "recent_release", "new"]),
    ],
)
async def test_find_accounts_paged_login_block_filter_returns_matching(
    repository: AccountRepository, is_blocked: bool, expected: list[str]
) -> None:
    accounts = await _login_block_accounts()

    page = await repository.find_accounts_paged(
        _list_query(),
        login_block=AccountLoginBlockFilter(
            is_blocked=is_blocked,
            locked_emails=["kim@kindoc.care", "none@kindoc.care"],
            inactive_before=_CUTOFF,
        ),
    )

    assert [account.id for account in page.items] == [accounts[name].id for name in expected]


async def test_find_accounts_paged_login_block_no_locked_emails_uses_inactivity_only(
    repository: AccountRepository,
) -> None:
    accounts = await _login_block_accounts()

    page = await repository.find_accounts_paged(
        _list_query(),
        login_block=AccountLoginBlockFilter(
            is_blocked=True, locked_emails=[], inactive_before=_CUTOFF
        ),
    )

    assert [account.id for account in page.items] == [
        accounts[name].id for name in ["never_visited", "old_visit", "old_release"]
    ]


async def test_update_totp_registration_unregistered_saves_once(
    repository: AccountRepository,
) -> None:
    account = await create_account(is_totp_registered=False)
    registered_at = datetime(2026, 12, 22, 1, 0, tzinfo=UTC)
    data = TotpRegistrationData(
        account_id=account.id,
        totp_secret_encrypted="encrypted-1",  # pragma: allowlist secret (테스트 전용 값)
        registered_at=registered_at,
        used_step=100,
    )
    second = TotpRegistrationData(
        account_id=account.id,
        totp_secret_encrypted="encrypted-2",  # pragma: allowlist secret (테스트 전용 값)
        registered_at=registered_at + timedelta(minutes=1),
        used_step=102,
    )

    first_saved = await repository.update_totp_registration(data)
    second_saved = await repository.update_totp_registration(second)

    assert (first_saved, second_saved) == (True, False)
    saved = await Account.get(id=account.id)
    assert (saved.totp_secret_encrypted, saved.totp_registered_at, saved.totp_last_used_step) == (
        "encrypted-1",
        registered_at,
        100,
    )


async def test_update_totp_last_used_step_only_moves_forward(
    repository: AccountRepository,
) -> None:
    account = await create_account()

    first = await repository.update_totp_last_used_step(account.id, 100)
    same = await repository.update_totp_last_used_step(account.id, 100)
    earlier = await repository.update_totp_last_used_step(account.id, 99)
    later = await repository.update_totp_last_used_step(account.id, 101)

    assert (first, same, earlier, later) == (True, False, False, True)
    assert (await Account.get(id=account.id)).totp_last_used_step == 101


async def test_update_totp_last_used_step_unregistered_returns_false(
    repository: AccountRepository,
) -> None:
    # 비밀번호 확인 뒤 2차 인증이 재설정된 계정에 쓴 구간을 남기지 않는다.
    account = await create_account(is_totp_registered=False)

    assert await repository.update_totp_last_used_step(account.id, 100) is False
    assert (await Account.get(id=account.id)).totp_last_used_step is None


async def test_delete_totp_registration_registered_clears_once_and_ends_login(
    repository: AccountRepository,
) -> None:
    account = await create_account(refresh_token_hash="a" * 64)
    await Account.filter(id=account.id).update(totp_last_used_step=100)

    first = await repository.delete_totp_registration(account.id)
    second = await repository.delete_totp_registration(account.id)

    assert (first, second) == (True, False)
    saved = await Account.get(id=account.id)
    assert (saved.totp_secret_encrypted, saved.totp_registered_at, saved.totp_last_used_step) == (
        None,
        None,
        None,
    )
    assert (saved.refresh_token_hash, saved.refresh_token_expires_at) == ("", None)


async def test_delete_totp_registration_unregistered_keeps_login(
    repository: AccountRepository,
) -> None:
    account = await create_account(is_totp_registered=False, refresh_token_hash="a" * 64)

    assert await repository.delete_totp_registration(account.id) is False
    assert (await Account.get(id=account.id)).refresh_token_hash == "a" * 64
