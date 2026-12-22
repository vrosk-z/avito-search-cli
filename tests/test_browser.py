from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from playwright.async_api import Error as PlaywrightError

from avito_search_cli import browser as browser_module
from avito_search_cli.browser import browser_options, host_os, open_browser, open_browser_session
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


def test_browser_options_with_profile_and_headful(tmp_path: Path) -> None:
    profile = tmp_path / "profile"
    settings = Settings(profile_dir=profile, headless=False)

    options = browser_options(settings)

    assert options["headless"] is False
    assert options["persistent_context"] is True
    assert options["user_data_dir"] == str(profile)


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


async def test_open_browser_uses_persistent_profile(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    captured: dict[str, object] = {}
    sentinel = object()

    class _StubCamoufox:
        def __init__(self, **options: object) -> None:
            captured.update(options)

        async def __aenter__(self) -> object:
            return sentinel

        async def __aexit__(self, *args: object) -> bool:
            return False

    monkeypatch.setattr(browser_module, "AsyncCamoufox", _StubCamoufox)
    profile = tmp_path / "profile"
    settings = Settings(profile_dir=profile, headless=False)

    async with open_browser(settings) as browser:
        assert browser is sentinel

    assert profile.is_dir()
    assert captured["persistent_context"] is True
    assert captured["user_data_dir"] == str(profile)
    assert captured["headless"] is False


class _FakeSessionPage:
    def __init__(self) -> None:
        self.goto_url: str | None = None
        self.handlers: dict[str, list[object]] = {}

    def on(self, event: str, handler: object) -> None:
        self.handlers.setdefault(event, []).append(handler)

    async def goto(self, url: str, **kwargs: object) -> None:
        self.goto_url = url

    def is_closed(self) -> bool:
        return False

    def emit_close(self) -> None:
        for handler in self.handlers.get("close", []):
            if callable(handler):
                handler(self)


class _FakeSessionBrowser:
    def __init__(self, page: _FakeSessionPage) -> None:
        self.page = page
        self.handlers: dict[str, list[object]] = {}

    def on(self, event: str, handler: object) -> None:
        self.handlers.setdefault(event, []).append(handler)

    async def new_page(self) -> _FakeSessionPage:
        return self.page


async def test_open_browser_session_waits_until_page_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = _FakeSessionPage()
    browser = _FakeSessionBrowser(page)

    @asynccontextmanager
    async def fake_open_browser(settings: Settings) -> AsyncGenerator[_FakeSessionBrowser]:
        yield browser

    monkeypatch.setattr(browser_module, "open_browser", fake_open_browser)
    task = asyncio.create_task(open_browser_session("https://www.avito.ru/", Settings()))
    for _ in range(10):
        if page.goto_url is not None:
            break
        await asyncio.sleep(0)

    assert not task.done()
    assert page.goto_url == "https://www.avito.ru/"

    page.emit_close()
    await asyncio.wait_for(task, timeout=1)
