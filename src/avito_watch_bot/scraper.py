"""Fetch Avito search pages and extract listings."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable
from typing import Literal, Protocol

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from .browser import open_browser
from .config import Settings
from .errors import BlockedError, HttpStatusError, NavigationError, PageParseError
from .models import Listing
from .parse import (
    EXTRACT_ITEMS_JS,
    ITEM_SELECTOR,
    is_blocked_page,
    is_challenge_page,
    is_empty_search_page,
    listings_from_raw,
    page_url,
    validate_search_url,
)

BODY_TEXT_JS = "() => document.body ? document.body.innerText : ''"
CHALLENGE_STATUS = 439
CHALLENGE_POLL_S = 1.0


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
    ) -> Awaitable[list[dict[str, str]]]: ...

    def evaluate(self, expression: str) -> Awaitable[str]: ...

    def title(self) -> Awaitable[str]: ...

    def close(self) -> Awaitable[None]: ...


async def _page_state(page: PageLike) -> tuple[str, str]:
    title = await page.title()
    body = await page.evaluate(BODY_TEXT_JS)
    return title, body


async def _wait_for_challenge_items(
    page: PageLike, url: str, settings: Settings
) -> list[dict[str, str]]:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + settings.challenge_timeout_s
    while True:
        try:
            raw = await page.eval_on_selector_all(ITEM_SELECTOR, EXTRACT_ITEMS_JS)
        except PlaywrightError:
            raw = []
        if raw:
            return raw
        remaining = deadline - loop.time()
        if remaining <= 0:
            break
        await asyncio.sleep(min(CHALLENGE_POLL_S, remaining))
    title, body = await _page_state(page)
    if is_blocked_page(title, body) or is_challenge_page(title, body):
        raise BlockedError(url, title)
    raise PageParseError(url, title)


async def _extract_page(page: PageLike, url: str, settings: Settings) -> list[Listing]:
    try:
        response = await page.goto(
            url, wait_until="domcontentloaded", timeout=settings.timeout_s * 1000
        )
    except (PlaywrightTimeoutError, PlaywrightError) as exc:
        raise NavigationError(url, str(exc)) from exc
    if response is not None and response.status >= 400:
        title, body = await _page_state(page)
        if response.status == CHALLENGE_STATUS or is_challenge_page(title, body):
            raw = await _wait_for_challenge_items(page, url, settings)
        elif is_blocked_page(title, body):
            raise BlockedError(url, title)
        else:
            raise HttpStatusError(response.status, url)
    else:
        title = await page.title()
        if is_challenge_page(title, ""):
            raw = await _wait_for_challenge_items(page, url, settings)
        elif is_blocked_page(title, ""):
            raise BlockedError(url, title)
        else:
            try:
                await page.wait_for_selector(
                    ITEM_SELECTOR, timeout=settings.selector_timeout_s * 1000
                )
            except PlaywrightTimeoutError:
                pass
            raw = await page.eval_on_selector_all(ITEM_SELECTOR, EXTRACT_ITEMS_JS)
    if not raw:
        title, body = await _page_state(page)
        if is_challenge_page(title, body):
            raw = await _wait_for_challenge_items(page, url, settings)
        if not raw:
            if is_blocked_page(title, body):
                raise BlockedError(url, title)
            if is_empty_search_page(title, body):
                return []
            raise PageParseError(url, title)
    try:
        listings = listings_from_raw(raw)
    except ValueError as exc:
        raise PageParseError(url, title) from exc
    if not listings:
        raise PageParseError(url, title)
    return listings


async def scrape_pages(page: PageLike, url: str, settings: Settings) -> list[Listing]:
    seen: dict[str, Listing] = {}
    for index in range(1, settings.pages + 1):
        target = page_url(url, index)
        listings = await _extract_page(page, target, settings)
        if not listings:
            break
        added = 0
        for listing in listings:
            if listing.item_id not in seen:
                seen[listing.item_id] = listing
                added += 1
        if index > 1 and added == 0:
            break
        if index < settings.pages and settings.delay_s > 0:
            await asyncio.sleep(settings.delay_s)
    return list(seen.values())


async def parse_search(url: str, settings: Settings) -> list[Listing]:
    search_url = validate_search_url(url)
    async with open_browser(settings) as browser:
        page = await browser.new_page()
        try:
            return await scrape_pages(page, search_url, settings)
        finally:
            await page.close()
