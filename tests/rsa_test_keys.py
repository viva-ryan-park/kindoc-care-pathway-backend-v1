"""시험용 미리보기 토큰 키 쌍. 시험을 돌릴 때마다 새로 만든다 (키 파일을 저장소에 두지 않는다)."""

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

_KEY_SIZE = 2048
_PUBLIC_EXPONENT = 65537


def _generate() -> tuple[str, str]:
    key = rsa.generate_private_key(public_exponent=_PUBLIC_EXPONENT, key_size=_KEY_SIZE)
    private_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    public_pem = (
        key.public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        .decode()
    )
    return private_pem, public_pem


TEST_PREVIEW_PRIVATE_KEY, TEST_PREVIEW_PUBLIC_KEY = _generate()
