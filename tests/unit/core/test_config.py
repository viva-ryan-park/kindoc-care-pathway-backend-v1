"""설정 검증. .env 를 읽지 않고 필요한 값만 넣는다."""

import base64
from datetime import time
from typing import Any

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from pydantic import SecretStr, ValidationError

from app.core.config import Settings
from app.db.config import build_tortoise_config
from app.integrations.innerpink.client import InnerpinkClient
from app.integrations.innerpink.dependencies import (
    get_health_age_client,
    get_innerpink_client,
    get_preview_token_issuer,
)
from app.integrations.innerpink.preview_tokens import PreviewTokenIssuer
from app.integrations.msghub.dependencies import get_msghub_client
from app.integrations.portone.dependencies import get_portone_client
from tests.rsa_test_keys import TEST_PREVIEW_PRIVATE_KEY
from tests.totp_test_keys import TEST_TOTP_ENCRYPTION_KEY

_MSGHUB_URL = "mysql://unit:unit@127.0.0.1:2/msg_hub"  # pragma: allowlist secret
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
        "totp_encryption_key": SecretStr(TEST_TOTP_ENCRYPTION_KEY),
        "innerpink_result_page_base_url": "https://innerpink-result.test",
        "msghub_database_url": SecretStr(_MSGHUB_URL),
        "adoc_web_url": "https://checkup.test",
        "portone_api_key": SecretStr("unit-test-only-portone-key"),
        "portone_api_secret": SecretStr("unit-test-only-portone-secret"),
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


@pytest.mark.parametrize("environment", ["dev", "qa", "prod"])
@pytest.mark.parametrize("url", [None, "", "http://innerpink-result.test"])
def test_settings_missing_or_http_result_page_url_outside_local_fails(
    environment: str, url: str | None
) -> None:
    with pytest.raises(ValidationError, match="INNERPINK_RESULT_PAGE_BASE_URL"):
        _settings(environment=environment, innerpink_result_page_base_url=url)


@pytest.mark.parametrize(("url", "enabled"), [("http://localhost:8100", True), (None, False)])
def test_get_health_age_client_in_local_is_enabled_only_with_url(
    url: str | None, enabled: bool
) -> None:
    client = get_health_age_client(
        _settings(environment="local", innerpink_result_page_base_url=url)
    )

    assert client.enabled is enabled


@pytest.mark.parametrize("environment", ["dev", "qa", "prod"])
@pytest.mark.parametrize("name", ["portone_api_key", "portone_api_secret"])
@pytest.mark.parametrize("value", [None, SecretStr("")])
def test_settings_missing_portone_key_outside_local_fails(
    environment: str, name: str, value: SecretStr | None
) -> None:
    with pytest.raises(ValidationError, match=f"{name.upper()} 은"):
        _settings(environment=environment, **{name: value})


@pytest.mark.parametrize("environment", ["dev", "qa", "prod"])
def test_settings_local_verification_outside_local_fails(environment: str) -> None:
    with pytest.raises(ValidationError, match="EXAMINEE_LOCAL_VERIFICATION_ENABLED"):
        _settings(environment=environment, examinee_local_verification_enabled=True)


def test_settings_local_verification_is_off_when_environment_is_missing() -> None:
    # ENVIRONMENT 와 포트원 키가 함께 빠진 배포. 로컬로 뜨지만 본인인증은 풀리지 않는다
    settings = _settings(portone_api_key=None, portone_api_secret=None)

    assert settings.environment == "local"
    assert settings.examinee_local_verification_enabled is False
    assert get_portone_client(settings).enabled is False


def test_settings_local_verification_in_local_is_allowed() -> None:
    settings = _settings(environment="local", examinee_local_verification_enabled=True)

    assert settings.examinee_local_verification_enabled is True


@pytest.mark.parametrize(
    ("environment", "is_deleted"), [("local", False), ("dev", False), ("qa", False), ("prod", True)]
)
def test_get_portone_client_deletes_certification_only_in_prod(
    environment: str, is_deleted: bool
) -> None:
    client = get_portone_client(_settings(environment=environment))

    assert client.enabled is True
    assert client._delete_after_read is is_deleted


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
        "totp_encryption_key": SecretStr(TEST_TOTP_ENCRYPTION_KEY),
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
        settings.innerpink_preview_token_seconds,
    ) == (3, 10, 2, 10)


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
    # 세 형식을 받아 PEM 으로 바꿔 둔다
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


@pytest.mark.parametrize("environment", ["dev", "qa", "prod"])
@pytest.mark.parametrize(
    ("name", "message"),
    [("msghub_database_url", "MSGHUB_DATABASE_URL"), ("adoc_web_url", "ADOC_WEB_URL")],
)
def test_settings_missing_msghub_value_outside_local_fails(
    environment: str, name: str, message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        _settings(environment=environment, **{name: None})


@pytest.mark.parametrize("environment", ["local", "test"])
def test_settings_without_msghub_in_local_is_allowed(environment: str) -> None:
    settings = _settings(environment=environment, msghub_database_url=None, adoc_web_url=None)

    assert (settings.msghub_url, settings.adoc_web_url) == (None, None)


def test_settings_msghub_defaults_match_decision() -> None:
    settings = _settings()

    assert (settings.msghub_url, settings.evaluation_alimtalk_send_time) == (
        _MSGHUB_URL,
        time(14, 0),
    )


def test_settings_msghub_error_hides_url() -> None:
    with pytest.raises(ValidationError) as error:
        _settings(environment="prod", adoc_web_url=None)

    assert "unit:unit" not in str(error.value)


@pytest.mark.parametrize(("url", "enabled"), [(_MSGHUB_URL, True), (None, False)])
def test_get_msghub_client_is_enabled_only_with_url(url: str | None, enabled: bool) -> None:
    client = get_msghub_client(_settings(environment="local", msghub_database_url=url))

    assert client.enabled is enabled


def test_build_tortoise_config_adds_msghub_without_migrations() -> None:
    config = build_tortoise_config("mysql://a:b@127.0.0.1:1/main", _MSGHUB_URL)

    assert config["apps"]["msghub"] == {
        "models": ["app.integrations.msghub.models"],
        "default_connection": "msghub",
    }
    assert config["connections"]["msghub"]["credentials"]["database"] == "msg_hub"
    assert set(build_tortoise_config("mysql://a:b@127.0.0.1:1/main")["apps"]) == {"models"}


@pytest.mark.parametrize("key", ["", "not-a-fernet-key", "0" * 44])
def test_settings_invalid_totp_encryption_key_fails(key: str) -> None:
    # 2차 인증 암호화 키가 비었거나 모양이 틀리면 앱이 뜨지 않는다 (보안 준수 기준 LG-04)
    with pytest.raises(ValidationError, match="TOTP_ENCRYPTION_KEY"):
        _settings(totp_encryption_key=SecretStr(key))


def test_settings_missing_totp_encryption_key_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TOTP_ENCRYPTION_KEY", raising=False)
    values: dict[str, Any] = {
        "database_url": "mysql://unit:unit@127.0.0.1:1/unit",  # pragma: allowlist secret
        "jwt_secret": SecretStr("unit-test-only-jwt-secret-" + "0" * 40),
        "innerpink_base_url": "https://innerpink.test",
        "innerpink_api_key": SecretStr("unit-test-only-innerpink-key"),
        "ai_callback_api_key": SecretStr(_CALLBACK_KEY),
        "ai_user_key_secret": SecretStr("unit-test-only-ai-user-key-secret-" + "0" * 40),
        "innerpink_preview_jwt_private_key": SecretStr(TEST_PREVIEW_PRIVATE_KEY),
    }

    with pytest.raises(ValidationError, match="totp_encryption_key"):
        Settings(_env_file=None, **values)


def test_settings_totp_issuer_defaults_to_product_name() -> None:
    assert _settings().totp_issuer == "Kindoc Care Pathway"
