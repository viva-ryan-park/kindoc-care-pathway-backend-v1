"""비밀번호 해시 (bcrypt).

bcrypt 는 CPU 를 오래 쓰는 동기 함수다. async 코드에서는 `asyncio.to_thread()` 로 부른다.
"""

import bcrypt

# bcrypt 작업 비용. 값이 1 오르면 계산 시간이 두 배가 된다.
_BCRYPT_ROUNDS = 12
# bcrypt 는 72 바이트까지만 쓴다. 더 긴 입력은 오류가 나므로 앞 72 바이트만 쓴다.
_BCRYPT_MAX_BYTES = 72


def hash_password(password: str) -> str:
    """비밀번호를 솔트가 들어간 bcrypt 해시 문자열로 바꾼다."""
    hashed = bcrypt.hashpw(_to_bcrypt_input(password), bcrypt.gensalt(rounds=_BCRYPT_ROUNDS))
    return hashed.decode()


def verify_password(password: str, password_hash: str) -> bool:
    """비밀번호가 해시와 맞는지 확인한다."""
    return bcrypt.checkpw(_to_bcrypt_input(password), password_hash.encode())


def _to_bcrypt_input(password: str) -> bytes:
    return password.encode()[:_BCRYPT_MAX_BYTES]
