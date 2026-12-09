import pytest

from app.lib.passwords import hash_password, is_valid_password, verify_password


def test_hash_password_same_password_returns_different_salted_hashes() -> None:
    first = hash_password("Password1!")
    second = hash_password("Password1!")

    assert first != second
    assert first.startswith("$2b$12$")


def test_verify_password_matching_password_returns_true() -> None:
    password_hash = hash_password("Password1!")

    assert verify_password("Password1!", password_hash)
    assert not verify_password("Password1?", password_hash)


@pytest.mark.parametrize(
    "password",
    ["Password1!", "a1!aaaaa", "한글Password1!", "x" * 61 + "a1!"],
)
def test_is_valid_password_letter_digit_special_returns_true(password: str) -> None:
    assert is_valid_password(password)


@pytest.mark.parametrize(
    ("password", "reason"),
    [
        ("Pass1!", "7자 이하"),
        ("x" * 62 + "a1!", "65자 이상"),
        ("Password!!", "숫자 없음"),
        ("12345678!", "영문 없음"),
        ("Password12", "특수문자 없음"),
        ("한글한글1!" + "가" * 20, "영문 없음 (한글은 영문으로 세지 않음)"),
        ("가" * 24 + "a1!", "72 바이트 초과"),
    ],
)
def test_is_valid_password_rule_violation_returns_false(password: str, reason: str) -> None:
    assert not is_valid_password(password), reason
