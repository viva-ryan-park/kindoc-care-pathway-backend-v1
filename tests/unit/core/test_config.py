"""설정 검증. .env 를 읽지 않고 필요한 값만 넣는다."""

import base64
from typing import Any

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from pydantic import SecretStr, ValidationError

from app.core.config import Settings
from app.integrations.innerpink.client import InnerpinkClient
from app.integrations.innerpink.dependencies import get_innerpink_client, get_preview_token_issuer
from app.integrations.innerpink.preview_tokens import PreviewTokenIssuer
from tests.rsa_test_keys import TEST_PREVIEW_PRIVATE_KEY

_CALLBACK_KEY = "unit-test-only-ai-callback-key-" + "0" * 40  # pragma: allowlist secret
# RSA 가 아닌 개인 키 (시험 때 새로 만든다)
_EC_PRIVATE_KEY = (
    ec.generate_private_key(ec.SECP256R1())
    .private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    .decode()
)


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "database_url": "mysql://unit:unit@127.0.0.1:1/unit",  # pragma: allowlist secret
        "jwt_secret": SecretStr("unit-test-only-jwt-secret-" + "0" * 40),
        "innerpink_base_url": "https://innerpink.test",
        "innerpink_api_key": SecretStr("unit-test-only-innerpink-key"),
        "ai_callback_api_key": SecretStr(_CALLBACK_KEY),
        "ai_user_key_secret": SecretStr("unit-test-only-ai-user-key-secret-" + "0" * 40),
        "innerpink_preview_jwt_private_key": SecretStr(TEST_PREVIEW_PRIVATE_KEY),
    }
    return Settings(_env_file=None, **(values | overrides))


@pytest.mark.parametrize("environment", ["dev", "qa", "prod"])
def test_settings_http_innerpink_url_outside_local_fails(environment: str) -> None:
    with pytest.raises(ValidationError, match="INNERPINK_BASE_URL"):
        _settings(environment=environment, innerpink_base_url="http://innerpink.test")


@pytest.mark.parametrize("environment", ["local", "test"])
def test_settings_http_innerpink_url_in_local_is_allowed(environment: str) -> None:
    settings = _settings(environment=environment, innerpink_base_url="http://localhost:8100")

    assert settings.innerpink_base_url == "http://localhost:8100"


def test_settings_https_innerpink_url_in_prod_is_allowed() -> None:
    settings = _settings(environment="prod")

    assert settings.innerpink_base_url == "https://innerpink.test"


@pytest.mark.parametrize(
    "name",
    [
        "innerpink_base_url",
        "innerpink_api_key",
        "ai_callback_api_key",
        "ai_user_key_secret",
        "innerpink_preview_jwt_private_key",
    ],
)
def test_settings_missing_ai_value_fails(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(name.upper(), raising=False)
    values: dict[str, Any] = {
        "database_url": "mysql://unit:unit@127.0.0.1:1/unit",  # pragma: allowlist secret
        "jwt_secret": SecretStr("unit-test-only-jwt-secret-" + "0" * 40),
        "innerpink_base_url": "https://innerpink.test",
        "innerpink_api_key": SecretStr("unit-test-only-innerpink-key"),
        "ai_callback_api_key": SecretStr(_CALLBACK_KEY),
        "ai_user_key_secret": SecretStr("unit-test-only-ai-user-key-secret-" + "0" * 40),
        "innerpink_preview_jwt_private_key": SecretStr(TEST_PREVIEW_PRIVATE_KEY),
    }
    del values[name]

    with pytest.raises(ValidationError, match=name):
        Settings(_env_file=None, **values)


@pytest.mark.parametrize("name", ["ai_callback_api_key", "ai_user_key_secret"])
def test_settings_short_ai_secret_fails(name: str) -> None:
    with pytest.raises(ValidationError, match=name):
        _settings(**{name: SecretStr("0" * 63)})


def test_settings_ai_defaults_match_decision() -> None:
    settings = _settings()

    assert (
        settings.innerpink_connect_timeout_seconds,
        settings.innerpink_read_timeout_seconds,
        settings.innerpink_retry_count,
        settings.ai_regenerate_wait_seconds,
        settings.innerpink_preview_token_seconds,
    ) == (3, 10, 2, 600, 10)


def test_get_innerpink_client_builds_from_settings() -> None:
    client = get_innerpink_client(_settings())

    assert isinstance(client, InnerpinkClient)


def _stored_key(settings: Settings) -> str:
    return settings.innerpink_preview_jwt_private_key.get_secret_value()


@pytest.mark.parametrize(
    "written",
    [
        TEST_PREVIEW_PRIVATE_KEY,
        TEST_PREVIEW_PRIVATE_KEY.replace("\n", "\\n"),
        base64.b64encode(TEST_PREVIEW_PRIVATE_KEY.encode()).decode(),
        f"  {TEST_PREVIEW_PRIVATE_KEY}  ",
    ],
    ids=["pem", "escaped-newline", "base64", "spaces"],
)
def test_settings_preview_key_accepts_legacy_formats(written: str) -> None:
    # 기존(adoc-backend)과 같은 세 형식을 받아 PEM 으로 바꿔 둔다
    settings = _settings(innerpink_preview_jwt_private_key=SecretStr(written))

    assert _stored_key(settings) == TEST_PREVIEW_PRIVATE_KEY.strip()


@pytest.mark.parametrize(
    "written",
    [
        "not-a-key-SENTINEL",
        base64.b64encode(b"not-a-key-SENTINEL").decode(),
        _EC_PRIVATE_KEY,
    ],
    ids=["text", "base64-text", "ec-key"],
)
def test_settings_preview_key_not_rsa_fails_without_value_in_error(written: str) -> None:
    with pytest.raises(ValidationError, match="INNERPINK_PREVIEW_JWT_PRIVATE_KEY") as error:
        _settings(innerpink_preview_jwt_private_key=SecretStr(written))

    # 시작 오류 로그에 키 값이 찍히지 않는다 (입력 값 자체를 싣지 않는다)
    assert "input_value" not in str(error.value)
    assert written not in str(error.value)
    assert "SENTINEL" not in str(error.value)
    assert "PRIVATE KEY" not in str(error.value)


def test_settings_error_hides_other_input_values() -> None:
    with pytest.raises(ValidationError) as error:
        _settings(environment="prod", innerpink_base_url="http://innerpink.test")

    assert "input_value" not in str(error.value)
    assert "unit-test-only" not in str(error.value)


def test_get_preview_token_issuer_builds_from_settings() -> None:
    issuer = get_preview_token_issuer(_settings())

    assert isinstance(issuer, PreviewTokenIssuer)
