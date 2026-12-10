import pytest

from app.lib.encryption import (
    DecryptionError,
    decrypt_text,
    encrypt_text,
    generate_encryption_key,
)


def test_encrypt_text_round_trip_returns_original() -> None:
    key = generate_encryption_key()

    encrypted = encrypt_text("JBSWY3DPEHPK3PXP", key)

    assert encrypted != "JBSWY3DPEHPK3PXP"
    assert decrypt_text(encrypted, key) == "JBSWY3DPEHPK3PXP"


def test_encrypt_text_same_value_twice_differs() -> None:
    key = generate_encryption_key()

    # 같은 값도 매번 다른 암호문이 된다 (암호문만 보고 같은 비밀값인지 알 수 없다)
    assert encrypt_text("value", key) != encrypt_text("value", key)


def test_decrypt_text_other_key_raises_decryption_error() -> None:
    encrypted = encrypt_text("value", generate_encryption_key())

    with pytest.raises(DecryptionError):
        decrypt_text(encrypted, generate_encryption_key())


def test_decrypt_text_tampered_raises_decryption_error() -> None:
    key = generate_encryption_key()
    encrypted = encrypt_text("value", key)
    tampered = encrypted[:-2] + ("A" if encrypted[-2] != "A" else "B") + encrypted[-1]

    with pytest.raises(DecryptionError):
        decrypt_text(tampered, key)
