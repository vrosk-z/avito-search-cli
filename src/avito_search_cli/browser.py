"""Camoufox browser sessions."""

from __future__ import annotations

import asyncio
import platform
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from camoucore.camoucat.async_api import AsyncCamoufox
from camoucore.exceptions import (
    CorruptedDownload,
    FpgenModelError,
    InvalidIP,
    InvalidProxy,
    LocaleError,
    MissingRelease,
    UnsupportedArchitecture,
    UnsupportedOS,
    UnsupportedVersion,
)
from playwright.async_api import Browser, BrowserContext
from playwright.async_api import Error as PlaywrightError

from .config import Settings
from .errors import BrowserError, NavigationError

_HOST_OS = {"Windows": "windows", "Darwin": "macos", "Linux": "linux"}
_LAUNCH_ERRORS = (
    CorruptedDownload,
    FpgenModelError,
    InvalidIP,
    InvalidProxy,
    LocaleError,
    MissingRelease,
    OSError,
    PlaywrightError,
    UnsupportedArchitecture,
    UnsupportedOS,
    UnsupportedVersion,
)


def host_os() -> str:
    name = platform.system()
    if name not in _HOST_OS:
        raise BrowserError(f"unsupported host OS: {name}")
    return _HOST_OS[name]


def _redact(settings: Settings, exc: BaseException) -> str:
    message = str(exc)
    if settings.proxy is not None:
        message = settings.proxy.redact(message)
    return message


def browser_options(settings: Settings) -> dict[str, object]:
    options: dict[str, object] = {
        "headless": settings.headless,
        "locale": "ru-RU",
        "os": host_os(),
        "telemetry": False,
    }
    if settings.proxy is not None:
        options["proxy"] = settings.proxy.as_playwright()
    if settings.profile_dir is not None:
        options["persistent_context"] = True
        options["user_data_dir"] = str(settings.profile_dir)
    return options


@asynccontextmanager
async def open_browser(settings: Settings) -> AsyncGenerator[Browser | BrowserContext]:
    try:
        if settings.profile_dir is not None:
            settings.profile_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        async with AsyncCamoufox(**browser_options(settings)) as browser:
            yield browser
    except _LAUNCH_ERRORS as exc:
        raise BrowserError(f"failed to start browser: {_redact(settings, exc)}") from exc


async def open_browser_session(url: str | None, settings: Settings) -> None:
    async with open_browser(settings) as browser:
        try:
            if isinstance(browser, BrowserContext) and browser.pages:
                page = browser.pages[0]
            else:
                page = await browser.new_page()
        except PlaywrightError as exc:
            raise BrowserError(f"failed to open browser page: {_redact(settings, exc)}") from exc
        closed = asyncio.Event()
        page.on("close", lambda *_: closed.set())
        if isinstance(browser, BrowserContext):
            browser.on("close", lambda *_: closed.set())
        else:
            browser.on("disconnected", lambda *_: closed.set())
        try:
            if url is not None:
                await page.goto(
                    url, wait_until="domcontentloaded", timeout=settings.timeout_s * 1000
                )
        except PlaywrightError as exc:
            raise NavigationError(url or "about:blank", _redact(settings, exc)) from exc
        if not page.is_closed():
            await closed.wait()
