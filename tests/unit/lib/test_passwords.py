from app.lib.passwords import hash_password, verify_password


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
