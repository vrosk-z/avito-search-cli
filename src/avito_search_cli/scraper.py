"""Fetch Avito search pages and extract listings."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable
from secrets import SystemRandom
from typing import Literal, Protocol

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from .browser import open_browser
from .config import Settings
from .errors import (
    AvitoError,
    BlockedError,
    BrowserError,
    HttpStatusError,
    NavigationError,
    PageParseError,
)
from .models import (
    Listing,
    PageError,
    PageResult,
    PriceError,
    ScrapeError,
    SearchResult,
    StopReason,
)
from .parse import (
    EXTRACT_ITEMS_JS,
    ITEM_SELECTOR,
    is_blocked_page,
    is_challenge_page,
    is_empty_search_page,
    listings_from_raw,
    page_start,
    page_url,
    validate_search_url,
)

BODY_TEXT_JS = "() => document.body ? document.body.innerText : ''"
CHALLENGE_STATUS = 439
CHALLENGE_POLL_S = 1.0
_RNG = SystemRandom()


class ResponseLike(Protocol):
    @property
    def status(self) -> int: ...


class PageLike(Protocol):
    @property
    def url(self) -> str: ...

    def goto(
        self,
        url: str,
        *,
        wait_until: Literal["commit", "domcontentloaded", "load", "networkidle"],
        timeout: float,
    ) -> Awaitable[ResponseLike | None]: ...

    def wait_for_selector(self, selector: str, *, timeout: float) -> Awaitable[object]: ...

    def eval_on_selector_all(
        self, selector: str, expression: str
    ) -> Awaitable[list[dict[str, object]]]: ...

    def evaluate(self, expression: str) -> Awaitable[str]: ...

    def title(self) -> Awaitable[str]: ...


def _reason(settings: Settings, exc: BaseException) -> str:
    text = str(exc)
    if settings.proxy is not None:
        text = settings.proxy.redact(text)
    return text


async def _page_title(page: PageLike, url: str, settings: Settings) -> str:
    try:
        return await page.title()
    except PlaywrightError as exc:
        raise NavigationError(url, f"failed to read page title: {_reason(settings, exc)}") from exc


async def _page_state(page: PageLike, url: str, settings: Settings) -> tuple[str, str]:
    title = await _page_title(page, url, settings)
    try:
        body = await page.evaluate(BODY_TEXT_JS)
    except PlaywrightError as exc:
        raise NavigationError(url, f"failed to read page body: {_reason(settings, exc)}") from exc
    return title, body


async def _eval_items(page: PageLike, url: str, settings: Settings) -> list[dict[str, object]]:
    try:
        return await page.eval_on_selector_all(ITEM_SELECTOR, EXTRACT_ITEMS_JS)
    except PlaywrightError as exc:
        raise NavigationError(url, f"failed to extract listings: {_reason(settings, exc)}") from exc


async def _wait_for_challenge_items(
    page: PageLike, url: str, settings: Settings
) -> list[dict[str, object]]:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + settings.challenge_timeout_s
    while True:
        items_error: PlaywrightError | None = None
        try:
            raw = await page.eval_on_selector_all(ITEM_SELECTOR, EXTRACT_ITEMS_JS)
        except PlaywrightError as exc:
            items_error = exc
            raw = []
        if raw:
            return raw
        if items_error is None:
            state_error: PlaywrightError | None = None
            title = ""
            body = ""
            try:
                title = await page.title()
                body = await page.evaluate(BODY_TEXT_JS)
            except PlaywrightError as exc:
                state_error = exc
            if state_error is None:
                if is_challenge_page(title, ""):
                    pass
                elif is_blocked_page(title, ""):
                    raise BlockedError(url, title)
                elif is_challenge_page(title, body):
                    pass
                elif is_blocked_page(title, body):
                    raise BlockedError(url, title)
                elif is_empty_search_page(title, body):
                    return []
        remaining = deadline - loop.time()
        if remaining <= 0:
            break
        await asyncio.sleep(min(CHALLENGE_POLL_S, remaining))
    title, body = await _page_state(page, url, settings)
    if is_challenge_page(title, body) or is_blocked_page(title, body):
        raise BlockedError(url, title)
    if is_empty_search_page(title, body):
        return []
    raise PageParseError(url, title)


async def _extract_from_page(
    page: PageLike, url: str, settings: Settings
) -> list[dict[str, object]]:
    title, body = await _page_state(page, url, settings)
    if is_challenge_page(title, ""):
        return await _wait_for_challenge_items(page, url, settings)
    if is_blocked_page(title, ""):
        raise BlockedError(url, title)
    raw = await _eval_items(page, url, settings)
    if raw:
        return raw
    if is_challenge_page(title, body):
        return await _wait_for_challenge_items(page, url, settings)
    if is_blocked_page(title, body):
        raise BlockedError(url, title)
    if is_empty_search_page(title, body):
        return []
    try:
        await page.wait_for_selector(ITEM_SELECTOR, timeout=settings.selector_timeout_s * 1000)
    except PlaywrightTimeoutError:
        # The selector wait is only a hint; extraction below decides if cards arrived.
        pass
    except PlaywrightError as exc:
        raise NavigationError(url, _reason(settings, exc)) from exc
    raw = await _eval_items(page, url, settings)
    if raw:
        return raw
    title, body = await _page_state(page, url, settings)
    if is_challenge_page(title, body):
        return await _wait_for_challenge_items(page, url, settings)
    if is_blocked_page(title, body):
        raise BlockedError(url, title)
    if is_empty_search_page(title, body):
        return []
    raise PageParseError(url, title)


async def _extract_page(
    page: PageLike, url: str, settings: Settings
) -> tuple[list[Listing], list[PriceError]]:
    try:
        response = await page.goto(
            url, wait_until="domcontentloaded", timeout=settings.timeout_s * 1000
        )
    except PlaywrightError as exc:
        raise NavigationError(url, _reason(settings, exc)) from exc
    title = ""
    if response is not None and response.status >= 400:
        title, body = await _page_state(page, url, settings)
        if response.status == CHALLENGE_STATUS or is_challenge_page(title, ""):
            raw = await _wait_for_challenge_items(page, url, settings)
        elif is_blocked_page(title, ""):
            raise BlockedError(url, title)
        elif is_challenge_page(title, body):
            raw = await _wait_for_challenge_items(page, url, settings)
        elif is_blocked_page(title, body):
            raise BlockedError(url, title)
        else:
            raise HttpStatusError(response.status, url)
    else:
        raw = await _extract_from_page(page, url, settings)
    if not raw:
        return [], []
    listings, price_errors = listings_from_raw(raw)
    if not listings:
        if not title:
            title = await _page_title(page, url, settings)
        raise PageParseError(url, title)
    return listings, price_errors


def _is_retryable(error: AvitoError) -> bool:
    if isinstance(error, (NavigationError, PageParseError)):
        return True
    if isinstance(error, HttpStatusError):
        return error.status in {408, 429} or 500 <= error.status < 600
    return False


def _retry_delay(settings: Settings, failed_attempt: int) -> float:
    delay = settings.retry_backoff_s
    for _ in range(1, failed_attempt):
        if delay >= settings.retry_max_backoff_s:
            break
        delay *= settings.retry_backoff_factor
    delay = min(delay, settings.retry_max_backoff_s)
    if settings.retry_jitter > 0:
        delay = min(
            delay * (1 + _RNG.uniform(0, settings.retry_jitter)), settings.retry_max_backoff_s
        )
    return delay


async def _extract_page_with_retries(
    page: PageLike, url: str, settings: Settings
) -> tuple[list[Listing], list[PriceError]]:
    attempt = 0
    while True:
        attempt += 1
        try:
            return await _extract_page(page, url, settings)
        except AvitoError as exc:
            if attempt > settings.retries or not _is_retryable(exc):
                raise
            delay = _retry_delay(settings, attempt)
            if delay > 0:
                await asyncio.sleep(delay)


async def scrape_pages(page: PageLike, url: str, settings: Settings) -> SearchResult:
    seen: dict[str, Listing] = {}
    pages: list[PageResult] = []
    errors: list[ScrapeError] = []
    stop_reason: StopReason = "completed"
    first_page = page_start(url, settings.pages_from)
    for offset in range(settings.pages):
        page_number = first_page + offset
        target = page_url(url, offset + 1, start_page=first_page)
        try:
            listings, price_errors = await _extract_page_with_retries(page, target, settings)
        except AvitoError as exc:
            errors.append(PageError(page=page_number, url=target, message=str(exc)))
            pages.append(PageResult(page=page_number, url=target, status="error", listings=()))
            stop_reason = "page_error"
            break
        if not listings:
            errors.extend(price_errors)
            pages.append(PageResult(page=page_number, url=target, status="empty", listings=()))
            stop_reason = "empty"
            break
        new_listings: list[Listing] = []
        limit_truncated_page = False
        for listing in listings:
            if listing.item_id in seen:
                continue
            if settings.limit is not None and len(seen) >= settings.limit:
                limit_truncated_page = True
                break
            seen[listing.item_id] = listing
            new_listings.append(listing)
        if limit_truncated_page:
            kept_ids = {listing.item_id for listing in new_listings}
            errors.extend(error for error in price_errors if error.item_id in kept_ids)
        else:
            errors.extend(price_errors)
        if offset > 0 and not new_listings:
            pages.append(PageResult(page=page_number, url=target, status="repeated", listings=()))
            stop_reason = "repeated"
            break
        pages.append(
            PageResult(
                page=page_number,
                url=target,
                status="ok",
                listings=tuple(new_listings),
            )
        )
        limit_reached = settings.limit is not None and len(seen) >= settings.limit
        if limit_reached and (limit_truncated_page or offset + 1 < settings.pages):
            stop_reason = "limit"
            break
        if offset + 1 < settings.pages and settings.delay_s > 0:
            await asyncio.sleep(settings.delay_s)
    return SearchResult(
        pages=tuple(pages),
        errors=tuple(errors),
        requested_pages=settings.pages,
        stop_reason=stop_reason,
    )


async def parse_search(url: str, settings: Settings) -> SearchResult:
    search_url = validate_search_url(url)
    async with open_browser(settings) as browser:
        try:
            page = await browser.new_page()
        except PlaywrightError as exc:
            raise BrowserError(f"failed to open browser page: {_reason(settings, exc)}") from exc
        try:
            return await scrape_pages(page, search_url, settings)
        finally:
            await page.close()
