from datetime import UTC, datetime, timedelta

import jwt
import pytest

from app.lib.tokens import (
    InvalidTokenError,
    TokenExpiredError,
    decode_access_token,
    decode_examinee_token,
    decode_refresh_token,
    encode_access_token,
    encode_examinee_token,
    encode_refresh_token,
    hash_token,
)

_SECRET = (
    "unit-test-only-jwt-secret-0123456789abcdef-0123456789abcdefghijkl"  # pragma: allowlist secret
)
_OTHER_SECRET = (
    "another-unit-test-jwt-secret-0123456789ab-0123456789abcdefghijklm"  # pragma: allowlist secret
)
_USER_KEY = "0b8f5c1e-3f6a-4d2b-9c7e-1a2b3c4d5e6f"
_REFRESH_TOKEN_HASH = "9f2c" * 16


def _expires_in(seconds: int) -> datetime:
    # JWT 의 exp 는 초 단위라 비교할 수 있게 마이크로초를 버린다.
    return datetime.now(UTC).replace(microsecond=0) + timedelta(seconds=seconds)


def _access_token(*, expires_at: datetime | None = None, secret: str = _SECRET) -> str:
    return encode_access_token(
        user_key=_USER_KEY,
        refresh_token_hash=_REFRESH_TOKEN_HASH,
        expires_at=expires_at or _expires_in(3600),
        secret=secret,
    )


def _refresh_token(*, expires_at: datetime | None = None, secret: str = _SECRET) -> str:
    return encode_refresh_token(
        user_key=_USER_KEY, expires_at=expires_at or _expires_in(3600), secret=secret
    )


def test_decode_access_token_valid_token_returns_same_claims() -> None:
    expires_at = _expires_in(3600)

    claims = decode_access_token(_access_token(expires_at=expires_at), _SECRET)

    assert claims.user_key == _USER_KEY
    assert claims.refresh_token_hash == _REFRESH_TOKEN_HASH
    assert claims.expires_at == expires_at


def test_decode_refresh_token_valid_token_returns_same_claims() -> None:
    expires_at = _expires_in(3600)

    claims = decode_refresh_token(_refresh_token(expires_at=expires_at), _SECRET)

    assert claims.user_key == _USER_KEY
    assert claims.expires_at == expires_at


def test_encode_refresh_token_same_claims_makes_different_tokens() -> None:
    # 같은 초에 다시 로그인하거나 비밀번호를 바꿔도 이전 토큰과 달라야 이전 토큰을 막을 수 있다.
    expires_at = _expires_in(3600)

    first = _refresh_token(expires_at=expires_at)
    second = _refresh_token(expires_at=expires_at)

    assert first != second
    assert hash_token(first) != hash_token(second)


def test_decode_refresh_token_without_jti_returns_claims() -> None:
    # jti 를 넣기 전에 발급한 토큰도 끝날 때까지 쓸 수 있다.
    expires_at = _expires_in(3600)
    token = jwt.encode({"user_key": _USER_KEY, "exp": expires_at}, _SECRET, algorithm="HS512")

    claims = decode_refresh_token(token, _SECRET)

    assert (claims.user_key, claims.expires_at) == (_USER_KEY, expires_at)


def test_encode_access_token_does_not_contain_email() -> None:
    payload = jwt.decode(_access_token(), _SECRET, algorithms=["HS384"])

    assert set(payload) == {"user_key", "refresh_token_hash", "exp"}


def test_decode_access_token_expired_raises_token_expired_error() -> None:
    with pytest.raises(TokenExpiredError):
        decode_access_token(_access_token(expires_at=_expires_in(-1)), _SECRET)


def test_decode_refresh_token_expired_raises_token_expired_error() -> None:
    with pytest.raises(TokenExpiredError):
        decode_refresh_token(_refresh_token(expires_at=_expires_in(-1)), _SECRET)


def test_decode_access_token_other_secret_raises_invalid_token_error() -> None:
    with pytest.raises(InvalidTokenError):
        decode_access_token(_access_token(secret=_OTHER_SECRET), _SECRET)


def test_decode_refresh_token_other_secret_raises_invalid_token_error() -> None:
    with pytest.raises(InvalidTokenError):
        decode_refresh_token(_refresh_token(secret=_OTHER_SECRET), _SECRET)


def test_decode_access_token_refresh_token_given_raises_invalid_token_error() -> None:
    with pytest.raises(InvalidTokenError):
        decode_access_token(_refresh_token(), _SECRET)


def test_decode_refresh_token_access_token_given_raises_invalid_token_error() -> None:
    with pytest.raises(InvalidTokenError):
        decode_refresh_token(_access_token(), _SECRET)


@pytest.mark.parametrize("algorithm", ["HS256", "HS512"])
def test_decode_access_token_other_algorithm_raises_invalid_token_error(algorithm: str) -> None:
    payload = {
        "user_key": _USER_KEY,
        "refresh_token_hash": _REFRESH_TOKEN_HASH,
        "exp": _expires_in(3600),
    }
    token = jwt.encode(payload, _SECRET, algorithm=algorithm)

    with pytest.raises(InvalidTokenError):
        decode_access_token(token, _SECRET)


def test_decode_access_token_unsigned_none_algorithm_raises_invalid_token_error() -> None:
    payload = {
        "user_key": _USER_KEY,
        "refresh_token_hash": _REFRESH_TOKEN_HASH,
        "exp": _expires_in(3600),
    }
    token = jwt.encode(payload, "", algorithm="none")

    with pytest.raises(InvalidTokenError):
        decode_access_token(token, _SECRET)


@pytest.mark.parametrize("missing", ["user_key", "refresh_token_hash", "exp"])
def test_decode_access_token_missing_claim_raises_invalid_token_error(missing: str) -> None:
    payload = {
        "user_key": _USER_KEY,
        "refresh_token_hash": _REFRESH_TOKEN_HASH,
        "exp": _expires_in(3600),
    }
    del payload[missing]
    token = jwt.encode(payload, _SECRET, algorithm="HS384")

    with pytest.raises(InvalidTokenError):
        decode_access_token(token, _SECRET)


def test_decode_access_token_empty_user_key_raises_invalid_token_error() -> None:
    payload = {"user_key": "", "refresh_token_hash": _REFRESH_TOKEN_HASH, "exp": _expires_in(60)}
    token = jwt.encode(payload, _SECRET, algorithm="HS384")

    with pytest.raises(InvalidTokenError):
        decode_access_token(token, _SECRET)


def test_decode_access_token_not_jwt_raises_invalid_token_error() -> None:
    with pytest.raises(InvalidTokenError):
        decode_access_token("not-a-jwt", _SECRET)


def test_hash_token_same_token_returns_same_sha256_hex() -> None:
    token = _refresh_token()

    assert hash_token(token) == hash_token(token)
    assert len(hash_token(token)) == 64
    assert hash_token(token) != hash_token(token + "x")


def test_examinee_token_round_trip() -> None:
    expires_at = _expires_in(1800)
    token = encode_examinee_token(
        report_type="FOLLOW_UP", report_key="report-key", expires_at=expires_at, secret=_SECRET
    )

    claims = decode_examinee_token(token, _SECRET)
    assert (claims.report_type, claims.report_key, claims.expires_at) == (
        "FOLLOW_UP",
        "report-key",
        expires_at,
    )
    # 보고서 종류와 키, 만료 시각만 들어 있다
    assert set(jwt.decode(token, options={"verify_signature": False})) == {
        "report_type",
        "report_key",
        "exp",
    }


@pytest.mark.parametrize("algorithm", ["HS384", "HS512"])
def test_examinee_token_signed_like_account_token_raises(algorithm: str) -> None:
    # 필요한 값이 다 있어도 계정 토큰의 서명 방식이면 받지 않는다
    payload = {"report_type": "FOLLOW_UP", "report_key": "report-key", "exp": _expires_in(1800)}

    with pytest.raises(InvalidTokenError):
        decode_examinee_token(jwt.encode(payload, _SECRET, algorithm=algorithm), _SECRET)


def test_examinee_token_expired_raises() -> None:
    token = encode_examinee_token(
        report_type="FOLLOW_UP",
        report_key="report-key",
        expires_at=_expires_in(-1),
        secret=_SECRET,
    )

    with pytest.raises(TokenExpiredError):
        decode_examinee_token(token, _SECRET)


@pytest.mark.parametrize(
    "token",
    [
        encode_examinee_token(
            report_type="FOLLOW_UP",
            report_key="report-key",
            expires_at=_expires_in(1800),
            secret=_OTHER_SECRET,
        ),
        encode_examinee_token(
            report_type="FOLLOW_UP", report_key="", expires_at=_expires_in(1800), secret=_SECRET
        ),
        # 보고서 종류가 없는 토큰
        encode_examinee_token(
            report_type="", report_key="report-key", expires_at=_expires_in(1800), secret=_SECRET
        ),
        _access_token(),
        _refresh_token(),
        "",
    ],
)
def test_examinee_token_other_token_raises(token: str) -> None:
    with pytest.raises(InvalidTokenError):
        decode_examinee_token(token, _SECRET)
