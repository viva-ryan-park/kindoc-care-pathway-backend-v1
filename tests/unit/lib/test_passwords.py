import pytest

from app.lib.passwords import hash_password, is_valid_password, verify_password


def test_verify_password_same_password_returns_true() -> None:
    password_hash = hash_password("Pathway!2026")

    assert verify_password("Pathway!2026", password_hash)


def test_verify_password_different_password_returns_false() -> None:
    password_hash = hash_password("Pathway!2026")

    assert not verify_password("Pathway!2027", password_hash)


def test_hash_password_same_password_makes_different_hashes() -> None:
    # 솔트가 매번 달라 같은 비밀번호라도 해시가 다르다.
    assert hash_password("Pathway!2026") != hash_password("Pathway!2026")


def test_hash_password_does_not_store_plain_password() -> None:
    assert "Pathway!2026" not in hash_password("Pathway!2026")


def test_verify_password_over_72_bytes_uses_first_72_bytes() -> None:
    long_password = "a" * 72 + "first"
    password_hash = hash_password(long_password)

    # 72 바이트 뒤가 달라도 같은 비밀번호로 본다.
    assert verify_password("a" * 72 + "second", password_hash)
    assert not verify_password("b" + "a" * 71 + "first", password_hash)


def test_verify_password_multibyte_password_cut_at_72_bytes() -> None:
    # 한글은 UTF-8 로 3 바이트다. 25 글자 = 75 바이트라 앞 24 글자(72 바이트)만 쓴다.
    password_hash = hash_password("가" * 25)

    assert verify_password("가" * 24, password_hash)


@pytest.mark.parametrize(
    "password",
    [
        "Abcdef1!",  # 8자
        "Abcdefgh1!" + "a" * 54,  # 64자
        "aB3~`|\\{}",  # 특수문자는 ASCII 문장 부호 모두
    ],
)
def test_is_valid_password_following_rule_returns_true(password: str) -> None:
    assert is_valid_password(password)


@pytest.mark.parametrize(
    "password",
    [
        "Abcde1!",  # 7자
        "Abcdefgh1!" + "a" * 55,  # 65자
        "abcdefgh!",  # 숫자 없음
        "12345678!",  # 영문 없음
        "Abcdefgh1",  # 특수문자 없음
        "Abcdef 1!",  # 공백
        "Abcdef1!가",  # 한글
        "Abcdef1!é",  # ASCII 가 아닌 영문
        "Abcdef1!\uff11",  # 전각 숫자 1
    ],
)
def test_is_valid_password_breaking_rule_returns_false(password: str) -> None:
    assert not is_valid_password(password)
