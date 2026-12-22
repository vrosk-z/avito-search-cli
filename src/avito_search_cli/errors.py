"""Domain errors raised by the parser."""

from __future__ import annotations


class AvitoError(Exception):
    """Base class for expected parser failures."""


class InvalidUrlError(AvitoError):
    """The supplied URL is not an Avito search URL."""


class BrowserError(AvitoError):
    """Camoufox failed to launch or reach the proxy."""


class NavigationError(AvitoError):
    """The browser could not load the page."""

    def __init__(self, url: str, reason: str) -> None:
        super().__init__(f"failed to load {url}: {reason}")
        self.url = url
        self.reason = reason


class HttpStatusError(AvitoError):
    """Avito answered with an unexpected HTTP status."""

    def __init__(self, status: int, url: str) -> None:
        super().__init__(f"HTTP {status} for {url}")
        self.status = status
        self.url = url


class BlockedError(AvitoError):
    """Avito served an anti-bot or access-denied page."""

    def __init__(self, url: str, title: str) -> None:
        super().__init__(f"Avito blocked the request for {url} (page title: {title!r})")
        self.url = url
        self.title = title


class PageParseError(AvitoError):
    """The page loaded but its listings could not be parsed."""

    def __init__(self, url: str, title: str, reason: str | None = None) -> None:
        if reason is None:
            message = f"no listings found on {url} (page title: {title!r})"
        else:
            message = f"failed to parse listings on {url} (page title: {title!r}): {reason}"
        super().__init__(message)
        self.url = url
        self.title = title
        self.reason = reason
