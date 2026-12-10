from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import pyotp
import pytest

from app.lib.totp import build_totp_uri, generate_totp_secret, verify_totp_code

_NOW = datetime(2026, 12, 10, 1, 0, 15, tzinfo=UTC)


def _code_at(secret: str, at: datetime) -> str:
    return pyotp.TOTP(secret).at(at)


def test_generate_totp_secret_is_base32_160_bits_and_random() -> None:
    secret = generate_totp_secret()

    assert len(secret) == 32
    assert set(secret) <= set("ABCDEFGHIJKLMNOPQRSTUVWXYZ234567")
    assert generate_totp_secret() != secret


def test_build_totp_uri_contains_issuer_and_account() -> None:
    uri = build_totp_uri(generate_totp_secret(), "admin@example.com", "Kindoc Care Pathway")

    parsed = urlparse(uri)
    assert (parsed.scheme, parsed.netloc) == ("otpauth", "totp")
    assert "admin%40example.com" in parsed.path
    assert parse_qs(parsed.query)["issuer"] == ["Kindoc Care Pathway"]


@pytest.mark.parametrize("offset_seconds", [-30, 0, 30])
def test_verify_totp_code_within_one_step_returns_step(offset_seconds: int) -> None:
    secret = generate_totp_secret()
    code = _code_at(secret, _NOW + timedelta(seconds=offset_seconds))

    step = verify_totp_code(secret, code, _NOW, None)

    assert step == pyotp.TOTP(secret).timecode(_NOW + timedelta(seconds=offset_seconds))


@pytest.mark.parametrize("offset_seconds", [-60, 60])
def test_verify_totp_code_two_steps_away_returns_none(offset_seconds: int) -> None:
    secret = generate_totp_secret()
    code = _code_at(secret, _NOW + timedelta(seconds=offset_seconds))

    assert verify_totp_code(secret, code, _NOW, None) is None


def test_verify_totp_code_already_used_step_returns_none() -> None:
    secret = generate_totp_secret()
    code = _code_at(secret, _NOW)
    used_step = verify_totp_code(secret, code, _NOW, None)

    # 같은 번호를 다시 넣으면 거절한다
    assert verify_totp_code(secret, code, _NOW, used_step) is None
    # 이전 구간 번호도 거절한다
    previous = _code_at(secret, _NOW - timedelta(seconds=30))
    assert verify_totp_code(secret, previous, _NOW, used_step) is None


@pytest.mark.parametrize("code", ["", "12345", "1234567", "12a456", " 123456"])
def test_verify_totp_code_malformed_returns_none(code: str) -> None:
    assert verify_totp_code(generate_totp_secret(), code, _NOW, None) is None
