"""비밀번호 해시와 작성 규칙 (보안 준수 기준 PW-01, PW-02).

bcrypt 는 CPU 를 오래 쓰는 동기 함수다. async 코드에서는 `asyncio.to_thread()` 로 부른다.
"""

import string

import bcrypt

# bcrypt 작업 비용. 값이 1 오르면 계산 시간이 두 배가 된다. 12 는 해시 하나에 수백 ms 정도다.
_BCRYPT_ROUNDS = 12
# bcrypt 는 72 바이트까지만 읽고 나머지는 버린다. 버려지는 부분이 생기지 않게 길이를 제한한다.
_BCRYPT_MAX_BYTES = 72

PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 64
_SPECIAL_CHARACTERS = frozenset(string.punctuation)


def hash_password(password: str) -> str:
    """비밀번호를 솔트가 들어간 bcrypt 해시 문자열로 바꾼다."""
    hashed = bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=_BCRYPT_ROUNDS))
    return hashed.decode()


def verify_password(password: str, password_hash: str) -> bool:
    """비밀번호가 해시와 맞는지 확인한다. 비교 시간은 값과 관계없이 일정하다."""
    return bcrypt.checkpw(password.encode(), password_hash.encode())


def is_valid_password(password: str) -> bool:
    """비밀번호 작성 규칙: 영문·숫자·특수문자를 모두 넣어 8~64자, UTF-8 72 바이트 이하.

    특수문자는 키보드의 ASCII 특수문자(string.punctuation)만 센다.
    """
    if not PASSWORD_MIN_LENGTH <= len(password) <= PASSWORD_MAX_LENGTH:
        return False
    if len(password.encode()) > _BCRYPT_MAX_BYTES:
        return False
    has_letter = any(character.isascii() and character.isalpha() for character in password)
    has_digit = any(character.isdigit() for character in password)
    has_special = any(character in _SPECIAL_CHARACTERS for character in password)
    return has_letter and has_digit and has_special
