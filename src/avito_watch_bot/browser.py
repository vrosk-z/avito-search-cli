"""Camoufox headless browser session."""

from __future__ import annotations

import platform
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from camoucore.camoucat.async_api import AsyncCamoufox
from camoucore.exceptions import InvalidIP, InvalidProxy
from playwright.async_api import Browser, BrowserContext

from .config import Settings
from .errors import BrowserError

_HOST_OS = {"Windows": "windows", "Darwin": "macos", "Linux": "linux"}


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
    except (InvalidIP, InvalidProxy) as exc:
        raise BrowserError(str(exc)) from exc
