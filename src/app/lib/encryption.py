"""DB 에 저장하는 민감한 값의 암호화 (보안 준수 기준 LG-04, 보안 로드맵 4).

Fernet(AES-128-CBC + HMAC-SHA256)을 쓴다. 암호문은 위조되면 풀리지 않는다.
키는 설정(시크릿 저장소)에만 두고 코드·저장소에 두지 않는다.
"""

from cryptography.fernet import Fernet, InvalidToken

__all__ = [
    "DecryptionError",
    "decrypt_text",
    "encrypt_text",
    "generate_encryption_key",
    "is_valid_encryption_key",
]


class DecryptionError(Exception):
    """암호문이 이 키로 만든 것이 아니거나 바뀌었다."""


def generate_encryption_key() -> str:
    """새 키. 운영 키는 이 함수로 만들어 시크릿 저장소에 넣는다."""
    return Fernet.generate_key().decode()


def encrypt_text(plain_text: str, key: str) -> str:
    return Fernet(key.encode()).encrypt(plain_text.encode()).decode()


def decrypt_text(encrypted_text: str, key: str) -> str:
    try:
        return Fernet(key.encode()).decrypt(encrypted_text.encode()).decode()
    except InvalidToken as error:
        raise DecryptionError from error


def is_valid_encryption_key(key: str) -> bool:
    """Fernet 키 모양(32바이트를 URL-safe base64 로 쓴 값)인지 본다."""
    try:
        Fernet(key.encode())
    except ValueError:
        return False
    return True
