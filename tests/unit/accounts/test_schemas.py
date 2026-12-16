"""계정 요청 스키마 — 이메일 형식, 롤에 맞는 칸, 목록 쿼리 기본값."""

import pytest
from pydantic import ValidationError

from app.accounts.schemas import (
    AccountCreateRequest,
    AccountListQuery,
    AccountPasswordResetRequest,
    AccountUpdateRequest,
)
from app.enums.accounts import AccountRole
from tests.factories.accounts import PASSWORD


def _request(email: str) -> AccountCreateRequest:
    return AccountCreateRequest.model_validate(
        {"email": email, "password": PASSWORD, "name": "홍길동", "account_role": AccountRole.ADMIN},
        by_name=True,
    )


def test_account_create_request_mixed_case_email_lowercases_domain_only() -> None:
    request = _request(" Kim@Kindoc.Care ")

    assert request.email == "Kim@kindoc.care"


@pytest.mark.parametrize("email", ["kim@kindoc", "kim@@kindoc.care", "kim kim@kindoc.care"])
def test_account_create_request_invalid_email_raises_validation_error(email: str) -> None:
    with pytest.raises(ValidationError):
        _request(email)


def test_account_list_query_no_size_uses_50() -> None:
    query = AccountListQuery()

    assert (query.page, query.size) == (1, 50)


@pytest.mark.parametrize("size", [0, 101])
def test_account_list_query_size_out_of_range_raises_validation_error(size: int) -> None:
    with pytest.raises(ValidationError):
        AccountListQuery.model_validate({"size": size}, by_name=True)


def _role_request(**fields: object) -> AccountCreateRequest:
    return AccountCreateRequest.model_validate(
        {"email": "kim@kindoc.care", "password": PASSWORD, "name": "홍길동", **fields},
        by_name=True,
    )


def test_account_create_request_no_manager_and_active_uses_defaults() -> None:
    request = _role_request(account_role=AccountRole.USER, center_code="H7")

    assert request.is_account_manager is False
    assert request.is_active is True


@pytest.mark.parametrize(
    "fields",
    [
        {"account_role": AccountRole.USER, "center_code": "H7"},
        {"account_role": AccountRole.ADMIN, "is_account_manager": True},
        {"account_role": AccountRole.ADMIN},
    ],
)
def test_account_create_request_fields_fit_role_passes(fields: dict[str, object]) -> None:
    _role_request(**fields)


@pytest.mark.parametrize(
    "fields",
    [
        {"account_role": AccountRole.USER},
        {"account_role": AccountRole.ADMIN, "center_code": "H7"},
        {"account_role": AccountRole.USER, "center_code": "H7", "is_account_manager": True},
    ],
)
def test_account_create_request_fields_not_fit_role_raises_validation_error(
    fields: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        _role_request(**fields)


def test_account_create_request_center_code_strips_spaces() -> None:
    request = _role_request(account_role=AccountRole.USER, center_code="  h7 ")

    assert request.center_code == "h7"


@pytest.mark.parametrize("center_code", ["", "   ", "H" + "1" * 50])
def test_account_create_request_blank_or_long_center_code_raises_validation_error(
    center_code: str,
) -> None:
    with pytest.raises(ValidationError):
        _role_request(account_role=AccountRole.USER, center_code=center_code)


def _update_request(**fields: object) -> AccountUpdateRequest:
    return AccountUpdateRequest.model_validate(
        {
            "name": "홍길동",
            "phone_number": "",
            "account_role": AccountRole.ADMIN,
            "center_code": None,
            "is_account_manager": False,
            "is_active": True,
            **fields,
        },
        by_name=True,
    )


@pytest.mark.parametrize(
    "fields",
    [
        {"account_role": AccountRole.USER, "center_code": None},
        {"account_role": AccountRole.ADMIN, "center_code": "H7"},
        {"account_role": AccountRole.USER, "center_code": "H7", "is_account_manager": True},
    ],
)
def test_account_update_request_fields_not_fit_role_raises_validation_error(
    fields: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        _update_request(**fields)


@pytest.mark.parametrize(
    "name",
    ["name", "phone_number", "account_role", "center_code", "is_account_manager", "is_active"],
)
def test_account_update_request_missing_field_raises_validation_error(name: str) -> None:
    fields = _update_request().model_dump(by_alias=False)
    del fields[name]

    with pytest.raises(ValidationError):
        AccountUpdateRequest.model_validate(fields, by_name=True)


@pytest.mark.parametrize("password", ["short1!", "onlyletters", "NoSpecial123"])
def test_account_password_reset_request_breaking_rule_raises_validation_error(
    password: str,
) -> None:
    with pytest.raises(ValidationError):
        AccountPasswordResetRequest.model_validate({"password": password}, by_name=True)
