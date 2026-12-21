from __future__ import annotations

from dataclasses import dataclass, field
from typing import TypedDict

import pytest
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from avito_watch_bot.config import Settings
from avito_watch_bot.errors import (
    BlockedError,
    HttpStatusError,
    NavigationError,
    PageParseError,
)
from avito_watch_bot.scraper import scrape_pages

SEARCH_URL = "https://www.avito.ru/moskva?q=iphone"
PAGE2_URL = f"{SEARCH_URL}&p=2"
PAGE3_URL = f"{SEARCH_URL}&p=3"


class PageFixture(TypedDict, total=False):
    status: int
    items: list[dict[str, str]]
    title: str
    body: str
    timeout: bool


@dataclass
class FakeResponse:
    status: int = 200


@dataclass
class FakePage:
    pages: dict[str, PageFixture]
    wait_times_out: bool = False
    visited: list[str] = field(default_factory=list)
    url: str = ""
    current: PageFixture = field(default_factory=PageFixture)

    async def goto(self, url: str, **kwargs: object) -> FakeResponse:
        self.visited.append(url)
        self.url = url
        self.current = self.pages.get(url, {})
        if self.current.get("timeout"):
            raise PlaywrightTimeoutError("navigation timeout")
        default_status = 404 if not self.current else 200
        return FakeResponse(status=self.current.get("status", default_status))

    async def wait_for_selector(self, selector: str, **kwargs: object) -> object:
        if self.wait_times_out:
            raise PlaywrightTimeoutError("selector timeout")
        return None

    async def eval_on_selector_all(self, selector: str, expression: str) -> list[dict[str, str]]:
        return list(self.current.get("items", []))

    async def evaluate(self, expression: str) -> str:
        return self.current.get("body", "")

    async def title(self) -> str:
        return self.current.get("title", "Авито")

    async def close(self) -> None:
        return None


def make_settings(*, pages: int = 1, challenge_timeout: float = 5.0) -> Settings:
    return Settings(
        pages=pages,
        delay_s=0,
        timeout_s=5,
        selector_timeout_s=1,
        challenge_timeout_s=challenge_timeout,
    )


def card(item_id: str) -> dict[str, str]:
    return {
        "item_id": item_id,
        "title": f"Item {item_id}",
        "href": f"/moskva/item_{item_id}",
        "price": "1 000 ₽",
    }


async def test_single_page() -> None:
    page = FakePage({SEARCH_URL: {"items": [card("1"), card("2")]}})

    listings = await scrape_pages(page, SEARCH_URL, make_settings())

    assert [item.item_id for item in listings] == ["1", "2"]
    assert page.visited == [SEARCH_URL]


async def test_pagination_and_deduplication() -> None:
    page = FakePage(
        {
            SEARCH_URL: {"items": [card("1"), card("2")]},
            PAGE2_URL: {"items": [card("2"), card("3")]},
        }
    )

    listings = await scrape_pages(page, SEARCH_URL, make_settings(pages=2))

    assert [item.item_id for item in listings] == ["1", "2", "3"]
    assert page.visited == [SEARCH_URL, PAGE2_URL]


async def test_stops_when_next_page_repeats_previous() -> None:
    page = FakePage(
        {
            SEARCH_URL: {"items": [card("1")]},
            PAGE2_URL: {"items": [card("1")]},
            PAGE3_URL: {"items": [card("2")]},
        }
    )

    listings = await scrape_pages(page, SEARCH_URL, make_settings(pages=3))

    assert [item.item_id for item in listings] == ["1"]
    assert page.visited == [SEARCH_URL, PAGE2_URL]


async def test_empty_search_returns_empty() -> None:
    page = FakePage(
        {
            SEARCH_URL: {
                "items": [],
                "title": "Авито",
                "body": "По вашему запросу ничего не найдено",
            }
        }
    )

    assert await scrape_pages(page, SEARCH_URL, make_settings()) == []


async def test_blocked_page_raises() -> None:
    page = FakePage(
        {SEARCH_URL: {"items": [], "title": "Доступ ограничен", "body": "Проблема с IP"}}
    )

    with pytest.raises(BlockedError):
        await scrape_pages(page, SEARCH_URL, make_settings())


async def test_http_error_raises() -> None:
    page = FakePage({SEARCH_URL: {"status": 500, "items": []}})

    with pytest.raises(HttpStatusError):
        await scrape_pages(page, SEARCH_URL, make_settings())


async def test_http_403_block_page_raises_blocked() -> None:
    page = FakePage(
        {SEARCH_URL: {"status": 403, "items": [], "title": "Доступ ограничен", "body": ""}}
    )

    with pytest.raises(BlockedError):
        await scrape_pages(page, SEARCH_URL, make_settings())


async def test_unknown_page_raises_parse_error() -> None:
    page = FakePage({SEARCH_URL: {"items": [], "title": "Avito", "body": "something else"}})

    with pytest.raises(PageParseError):
        await scrape_pages(page, SEARCH_URL, make_settings())


async def test_selector_timeout_still_extracts_items() -> None:
    page = FakePage({SEARCH_URL: {"items": [card("1")]}}, wait_times_out=True)

    listings = await scrape_pages(page, SEARCH_URL, make_settings())

    assert [item.item_id for item in listings] == ["1"]


async def test_navigation_error_raises() -> None:
    page = FakePage({SEARCH_URL: {"timeout": True}})

    with pytest.raises(NavigationError):
        await scrape_pages(page, SEARCH_URL, make_settings())


async def test_439_challenge_waits_for_items() -> None:
    page = FakePage(
        {
            SEARCH_URL: {
                "status": 439,
                "items": [card("1")],
                "title": "Доступ ограничен: проверка безопасности",
                "body": "Нужна небольшая проверка браузера",
            }
        }
    )

    listings = await scrape_pages(page, SEARCH_URL, make_settings())

    assert [item.item_id for item in listings] == ["1"]


async def test_challenge_timeout_raises_blocked() -> None:
    page = FakePage(
        {
            SEARCH_URL: {
                "status": 439,
                "items": [],
                "title": "Доступ ограничен: проверка безопасности",
                "body": "Нужна небольшая проверка браузера",
            }
        }
    )

    with pytest.raises(BlockedError):
        await scrape_pages(page, SEARCH_URL, make_settings(challenge_timeout=0.05))
