"""Camoufox headless browser session."""

from __future__ import annotations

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
from .errors import BrowserError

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


def browser_options(settings: Settings) -> dict[str, object]:
    options: dict[str, object] = {
        "headless": True,
        "locale": "ru-RU",
        "os": host_os(),
        "telemetry": False,
    }
    if settings.proxy is not None:
        options["proxy"] = settings.proxy.as_playwright()
    return options


@asynccontextmanager
async def open_browser(settings: Settings) -> AsyncGenerator[Browser]:
    try:
        async with AsyncCamoufox(**browser_options(settings)) as browser:
            if isinstance(browser, BrowserContext):
                raise BrowserError("expected a browser instance, got a persistent context")
            yield browser
    except _LAUNCH_ERRORS as exc:
        message = str(exc)
        if settings.proxy is not None:
            message = settings.proxy.redact(message)
        raise BrowserError(f"failed to start browser: {message}") from exc
