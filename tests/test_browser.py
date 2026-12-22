from __future__ import annotations

import pytest
from playwright.async_api import Error as PlaywrightError

from avito_search_cli import browser as browser_module
from avito_search_cli.browser import browser_options, host_os, open_browser
from avito_search_cli.config import ProxyConfig, Settings
from avito_search_cli.errors import BrowserError


def test_browser_options_headless_without_proxy() -> None:
    options = browser_options(Settings())
    assert options == {
        "headless": True,
        "locale": "ru-RU",
        "os": host_os(),
        "telemetry": False,
    }


def test_browser_options_with_proxy() -> None:
    settings = Settings(proxy=ProxyConfig.parse("socks5://user:pass@127.0.0.1:1080"))
    options = browser_options(settings)
    assert options["proxy"] == {
        "server": "socks5://127.0.0.1:1080",
        "username": "user",
        "password": "pass",
    }


class _FailingCamoufox:
    def __init__(self, expected: BaseException, **options: object) -> None:
        self.expected = expected
        self.options = options

    async def __aenter__(self) -> object:
        raise self.expected

    async def __aexit__(self, *args: object) -> bool:
        return False


async def test_open_browser_wraps_launch_error_and_redacts_proxy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    failure = PlaywrightError("launch failed for socks5://proxyuser:s3cr3t@127.0.0.1:1080")

    def make_camoufox(**options: object) -> _FailingCamoufox:
        return _FailingCamoufox(failure, **options)

    monkeypatch.setattr(browser_module, "AsyncCamoufox", make_camoufox)
    settings = Settings(proxy=ProxyConfig.parse("socks5://proxyuser:s3cr3t@127.0.0.1:1080"))

    with pytest.raises(BrowserError) as exc_info:
        async with open_browser(settings):
            pass

    message = str(exc_info.value)
    assert message.startswith("failed to start browser:")
    assert "proxyuser" not in message
    assert "s3cr3t" not in message
    assert "***" in message


async def test_open_browser_wraps_missing_binary(monkeypatch: pytest.MonkeyPatch) -> None:
    def make_camoufox(**options: object) -> _FailingCamoufox:
        return _FailingCamoufox(FileNotFoundError("executable missing"), **options)

    monkeypatch.setattr(browser_module, "AsyncCamoufox", make_camoufox)

    with pytest.raises(BrowserError, match="failed to start browser: executable missing"):
        async with open_browser(Settings()):
            pass
