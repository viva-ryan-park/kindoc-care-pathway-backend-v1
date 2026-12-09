from datetime import UTC, datetime, timedelta

import jwt
import pytest

from app.lib.tokens import (
    AccessTokenClaims,
    InvalidTokenError,
    decode_access_token,
    encode_access_token,
    generate_refresh_token,
    hash_token,
)

_SECRET = "unit-test-only-jwt-secret-0123456789abcdef"  # pragma: allowlist secret


def _claims(expires_in: timedelta = timedelta(hours=1)) -> AccessTokenClaims:
    now = datetime.now(UTC).replace(microsecond=0)
    return AccessTokenClaims(
        account_id=7,
        session_id=3,
        account_type="USER",
        center_id=11,
        issued_at=now,
        expires_at=now + expires_in,
    )


def test_decode_access_token_valid_token_returns_same_claims() -> None:
    claims = _claims()

    decoded = decode_access_token(encode_access_token(claims, _SECRET), _SECRET)

    assert decoded == claims


def test_decode_access_token_other_secret_raises_invalid() -> None:
    token = encode_access_token(_claims(), _SECRET)

    with pytest.raises(InvalidTokenError):
        decode_access_token(token, "other-secret-0123456789abcdef0123456789")


def test_decode_access_token_expired_raises_invalid() -> None:
    token = encode_access_token(_claims(expires_in=timedelta(seconds=-1)), _SECRET)

    with pytest.raises(InvalidTokenError):
        decode_access_token(token, _SECRET)


def test_decode_access_token_tampered_payload_raises_invalid() -> None:
    header, _payload, signature = encode_access_token(_claims(), _SECRET).split(".")
    other_payload = encode_access_token(
        AccessTokenClaims(**{**_claims().__dict__, "account_id": 1}),
        "attacker-secret-0123456789abcdef",
    ).split(".")[1]

    with pytest.raises(InvalidTokenError):
        decode_access_token(f"{header}.{other_payload}.{signature}", _SECRET)


def test_decode_access_token_none_algorithm_raises_invalid() -> None:
    # 서명 없는 토큰(alg=none)을 받아 주지 않는다
    token = jwt.encode({"sub": "7", "sid": 3, "typ": "access"}, key="", algorithm="none")

    with pytest.raises(InvalidTokenError):
        decode_access_token(token, _SECRET)


def test_decode_access_token_missing_claim_raises_invalid() -> None:
    token = jwt.encode({"sub": "7", "typ": "access"}, _SECRET, algorithm="HS256")

    with pytest.raises(InvalidTokenError):
        decode_access_token(token, _SECRET)


def test_decode_access_token_other_type_raises_invalid() -> None:
    now = datetime.now(UTC)
    payload = {"sub": "7", "sid": 3, "typ": "refresh", "iat": now, "exp": now + timedelta(hours=1)}
    token = jwt.encode(payload, _SECRET, algorithm="HS256")

    with pytest.raises(InvalidTokenError):
        decode_access_token(token, _SECRET)


def test_generate_refresh_token_returns_unique_random_values() -> None:
    tokens = {generate_refresh_token() for _ in range(100)}

    assert len(tokens) == 100
    assert all(len(token) >= 43 for token in tokens)


def test_hash_token_returns_sha256_hex() -> None:
    # SHA-256 표준 시험값 ("abc")
    expected = (
        "ba7816bf8f01cfea414140de5dae2223"  # pragma: allowlist secret
        "b00361a396177a9cb410ff61f20015ad"  # pragma: allowlist secret
    )
    assert hash_token("abc") == expected
