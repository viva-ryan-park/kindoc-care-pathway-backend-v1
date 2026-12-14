"""계정 요청 스키마 — 이메일 형식 검사."""

import pytest
from pydantic import ValidationError

from app.accounts.schemas import AccountCreateRequest
from app.enums.accounts import AccountType
from tests.factories.accounts import PASSWORD


def _request(email: str) -> AccountCreateRequest:
    return AccountCreateRequest.model_validate(
        {"email": email, "password": PASSWORD, "name": "홍길동", "account_type": AccountType.ADMIN},
        by_name=True,
    )


def test_account_create_request_mixed_case_email_lowercases_domain_only() -> None:
    request = _request(" Kim@Kindoc.Care ")

    assert request.email == "Kim@kindoc.care"


@pytest.mark.parametrize("email", ["kim@kindoc", "kim@@kindoc.care", "kim kim@kindoc.care"])
def test_account_create_request_invalid_email_raises_validation_error(email: str) -> None:
    with pytest.raises(ValidationError):
        _request(email)
