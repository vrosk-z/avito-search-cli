from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from avito_search_cli.config import ProxyConfig, Settings


def test_proxy_parse_http_with_credentials() -> None:
    proxy = ProxyConfig.parse("http://user:p%40ss@proxy.example:8080")
    assert proxy.server == "http://proxy.example:8080"
    assert proxy.username == "user"
    assert proxy.password is not None
    assert proxy.password.get_secret_value() == "p@ss"
    assert proxy.as_playwright() == {
        "server": "http://proxy.example:8080",
        "username": "user",
        "password": "p@ss",
    }


def test_proxy_parse_socks5_without_credentials() -> None:
    proxy = ProxyConfig.parse("socks5://127.0.0.1:1080")
    assert proxy.as_playwright() == {"server": "socks5://127.0.0.1:1080"}


def test_proxy_parse_ipv6() -> None:
    proxy = ProxyConfig.parse("socks5://[::1]:1080")
    assert proxy.server == "socks5://[::1]:1080"


def test_proxy_repr_hides_password() -> None:
    proxy = ProxyConfig.parse("http://user:secret@proxy.example:8080")
    assert "secret" not in repr(proxy)


def test_proxy_redact_hides_credentials_and_encoded_forms() -> None:
    proxy = ProxyConfig.parse("http://proxyuser:p%40ss@proxy.example:8080")
    text = "failed http://proxyuser:p%40ss@proxy.example:8080 with proxyuser:p@ss"

    redacted = proxy.redact(text)

    assert "proxyuser" not in redacted
    assert "p@ss" not in redacted
    assert "p%40ss" not in redacted
    assert redacted == "failed http://***:***@proxy.example:8080 with ***:***"


@pytest.mark.parametrize(
    "url",
    [
        "",
        "proxy.example:8080",
        "socks5h://proxy.example:1080",
        "http://proxy.example",
        "http://proxy.example:99999",
        "http://user:pass@proxy.example:8080/path",
        "http://:pass@proxy.example:8080",
    ],
)
def test_proxy_parse_rejects(url: str) -> None:
    with pytest.raises(ValueError):
        ProxyConfig.parse(url)


def test_settings_reads_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AVITO_PROXY", "socks5://user:pass@127.0.0.1:1080")
    monkeypatch.setenv("AVITO_PAGES", "2")
    monkeypatch.setenv("AVITO_PAGES_FROM", "4")
    monkeypatch.setenv("AVITO_LIMIT", "5")
    monkeypatch.setenv("AVITO_DELAY_S", "0")
    monkeypatch.setenv("AVITO_RETRIES", "3")
    monkeypatch.setenv("AVITO_RETRY_BACKOFF_S", "0.5")
    monkeypatch.setenv("AVITO_RETRY_BACKOFF_FACTOR", "3")
    monkeypatch.setenv("AVITO_RETRY_MAX_BACKOFF_S", "10")
    monkeypatch.setenv("AVITO_RETRY_JITTER", "0")
    monkeypatch.setenv("AVITO_SELECTOR_TIMEOUT_S", "7")

    settings = Settings()

    assert settings.proxy is not None
    assert settings.proxy.server == "socks5://127.0.0.1:1080"
    assert settings.pages == 2
    assert settings.pages_from == 4
    assert settings.limit == 5
    assert settings.delay_s == 0
    assert settings.retries == 3
    assert settings.retry_backoff_s == 0.5
    assert settings.retry_backoff_factor == 3
    assert settings.retry_max_backoff_s == 10
    assert settings.retry_jitter == 0
    assert settings.selector_timeout_s == 7


def test_settings_rejects_invalid_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AVITO_PROXY", "ftp://user:secret@proxy.example:21")
    with pytest.raises(ValidationError):
        Settings()


def test_settings_accepts_empty_proxy_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AVITO_PROXY", "")
    assert Settings().proxy is None


def test_settings_default_delay_is_three_seconds() -> None:
    settings = Settings()
    assert settings.delay_s == 3.0
    assert settings.pages_from is None
    assert settings.limit is None
    assert settings.profile_dir is None
    assert settings.headless is True


def test_settings_reads_profile_and_headless(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("AVITO_PROFILE_DIR", str(tmp_path / "profile"))
    monkeypatch.setenv("AVITO_HEADLESS", "false")

    settings = Settings()

    assert settings.profile_dir == tmp_path / "profile"
    assert settings.headless is False


def test_settings_accepts_empty_profile_dir_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AVITO_PROFILE_DIR", "")
    assert Settings().profile_dir is None


@pytest.mark.parametrize("value", [float("inf"), float("-inf"), float("nan")])
def test_settings_rejects_non_finite_timeouts(value: float) -> None:
    with pytest.raises(ValidationError):
        Settings(timeout_s=value)
    with pytest.raises(ValidationError):
        Settings(delay_s=value)
    with pytest.raises(ValidationError):
        Settings(retry_backoff_s=value)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"retries": -1},
        {"retry_backoff_s": -0.1},
        {"retry_backoff_factor": 0.5},
        {"retry_max_backoff_s": -1},
        {"retry_jitter": -0.1},
        {"retry_jitter": 1.1},
        {"selector_timeout_s": 0},
        {"pages_from": 0},
        {"pages_from": 101},
        {"limit": 0},
        {"limit": -1},
    ],
)
def test_settings_rejects_invalid_retry_config(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Settings.model_validate(kwargs)
