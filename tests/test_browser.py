from __future__ import annotations

from avito_watch_bot.browser import browser_options, host_os
from avito_watch_bot.config import ProxyConfig, Settings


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
