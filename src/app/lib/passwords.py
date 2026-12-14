"""비밀번호 규칙과 해시 (bcrypt).

bcrypt 는 CPU 를 오래 쓰는 동기 함수다. async 코드에서는 `asyncio.to_thread()` 로 부른다.
"""

import string

import bcrypt

# 비밀번호 규칙 (보안 점검표 PW-02). 새 비밀번호를 정하는 곳(변경, 계정 만들기)에서만 검사한다.
# 64자 ASCII 는 bcrypt 가 쓰는 72 바이트 안에 들어가 잘리지 않는다.
_MIN_LENGTH = 8
_MAX_LENGTH = 64
_LETTERS = frozenset(string.ascii_letters)
_DIGITS = frozenset(string.digits)
# 공백은 넣지 않는다. 앞뒤 공백을 잘못 넣고도 알아채기 어렵다.
_SPECIAL_CHARACTERS = frozenset(string.punctuation)
_ALLOWED_CHARACTERS = _LETTERS | _DIGITS | _SPECIAL_CHARACTERS
# 규칙을 어겼을 때 사용자에게 보일 문장
RULE_DESCRIPTION = "비밀번호는 8~64자이며 영문, 숫자, 특수문자를 각각 하나 이상 넣어야 합니다."

# bcrypt 작업 비용. 값이 1 오르면 계산 시간이 두 배가 된다.
_BCRYPT_ROUNDS = 12
# bcrypt 는 72 바이트까지만 쓴다. 더 긴 입력은 오류가 나므로 앞 72 바이트만 쓴다.
_BCRYPT_MAX_BYTES = 72


def is_valid_password(password: str) -> bool:
    """영문·숫자·특수문자(ASCII)를 각각 하나 이상 넣은 8~64자인지.

    그 밖의 문자(한글, 공백)가 있으면 거절한다.
    """
    characters = set(password)
    return (
        _MIN_LENGTH <= len(password) <= _MAX_LENGTH
        and characters <= _ALLOWED_CHARACTERS
        and bool(characters & _LETTERS)
        and bool(characters & _DIGITS)
        and bool(characters & _SPECIAL_CHARACTERS)
    )


def hash_password(password: str) -> str:
    """비밀번호를 솔트가 들어간 bcrypt 해시 문자열로 바꾼다."""
    hashed = bcrypt.hashpw(_to_bcrypt_input(password), bcrypt.gensalt(rounds=_BCRYPT_ROUNDS))
    return hashed.decode()


def verify_password(password: str, password_hash: str) -> bool:
    """비밀번호가 해시와 맞는지 확인한다."""
    return bcrypt.checkpw(_to_bcrypt_input(password), password_hash.encode())


def _to_bcrypt_input(password: str) -> bytes:
    return password.encode()[:_BCRYPT_MAX_BYTES]
