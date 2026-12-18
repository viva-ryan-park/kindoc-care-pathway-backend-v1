"""RSA 개인 키 PEM 정리와 확인. 환경 변수로 받은 키를 서명에 쓰기 전에 거친다."""

import base64
import binascii

from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
from cryptography.hazmat.primitives.serialization import load_pem_private_key

_PEM_BEGIN = "-----BEGIN"


def normalize_pem(value: str) -> str:
    """PEM 을 정리한다. 기존(adoc-backend)과 같은 세 형식을 받는다.

    - 줄바꿈이 있는 PEM
    - 줄바꿈을 `\\n` 두 글자로 적은 PEM (환경 변수 한 줄)
    - PEM 전체를 base64 로 감싼 값
    """
    value = value.strip()
    if value and not value.startswith(_PEM_BEGIN):
        try:
            decoded = base64.b64decode(value).decode("utf-8")
        except binascii.Error, UnicodeDecodeError:
            decoded = ""
        if decoded.startswith(_PEM_BEGIN):
            value = decoded.strip()
    return value.replace("\\n", "\n").strip()


def validate_rsa_private_key(pem: str) -> None:
    """RSA 개인 키 PEM 이 아니면 ValueError. 키 내용은 오류 문장에 넣지 않는다."""
    try:
        key = load_pem_private_key(pem.encode(), password=None)
    except (ValueError, TypeError) as error:
        raise ValueError("RSA 개인 키 PEM 이 아니다") from error
    if not isinstance(key, RSAPrivateKey):
        raise ValueError("RSA 개인 키 PEM 이 아니다")
