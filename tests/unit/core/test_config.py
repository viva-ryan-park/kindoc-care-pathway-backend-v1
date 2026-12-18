"""설정 검증. .env 를 읽지 않고 필요한 값만 넣는다."""

from typing import Any

import pytest
from pydantic import SecretStr, ValidationError

from app.core.config import Settings
from app.integrations.innerpink.client import InnerpinkClient
from app.integrations.innerpink.dependencies import get_innerpink_client

_CALLBACK_KEY = "unit-test-only-ai-callback-key-" + "0" * 40  # pragma: allowlist secret


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "database_url": "mysql://unit:unit@127.0.0.1:1/unit",  # pragma: allowlist secret
        "jwt_secret": SecretStr("unit-test-only-jwt-secret-" + "0" * 40),
        "innerpink_base_url": "https://innerpink.test",
        "innerpink_api_key": SecretStr("unit-test-only-innerpink-key"),
        "ai_callback_api_key": SecretStr(_CALLBACK_KEY),
        "ai_user_key_secret": SecretStr("unit-test-only-ai-user-key-secret-" + "0" * 40),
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
    "name", ["innerpink_base_url", "innerpink_api_key", "ai_callback_api_key", "ai_user_key_secret"]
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
    ) == (3, 10, 2, 600)


def test_get_innerpink_client_builds_from_settings() -> None:
    client = get_innerpink_client(_settings())

    assert isinstance(client, InnerpinkClient)
