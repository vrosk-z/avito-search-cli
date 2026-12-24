from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import TypedDict

import pytest
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from avito_search_cli import scraper
from avito_search_cli.config import ProxyConfig, Settings
from avito_search_cli.errors import BrowserError
from avito_search_cli.models import PageError, PageResult, PriceError, SearchResult
from avito_search_cli.scraper import _retry_delay, parse_search, scrape_pages

SEARCH_URL = "https://www.avito.ru/moskva?q=iphone"
PAGE2_URL = f"{SEARCH_URL}&p=2"
PAGE3_URL = f"{SEARCH_URL}&p=3"


class PageFixture(TypedDict, total=False):
    status: int
    items: list[dict[str, object]]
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
    items_after_wait: bool = False
    items_after_polls: int = 0
    wait_calls: int = 0
    eval_calls: int = 0
    visited: list[str] = field(default_factory=list)
    url: str = ""
    current: PageFixture = field(default_factory=PageFixture)
    title_error: PlaywrightError | None = None
    evaluate_error: PlaywrightError | None = None
    eval_error: PlaywrightError | None = None
    _wait_attempted: bool = field(default=False, init=False, repr=False)

    async def goto(self, url: str, **kwargs: object) -> FakeResponse:
        self.visited.append(url)
        self.url = url
        self.current = self.pages.get(url, {})
        if self.current.get("timeout"):
            raise PlaywrightTimeoutError("navigation timeout")
        default_status = 404 if not self.current else 200
        return FakeResponse(status=self.current.get("status", default_status))

    async def wait_for_selector(self, selector: str, **kwargs: object) -> object:
        self.wait_calls += 1
        self._wait_attempted = True
        if self.wait_times_out:
            raise PlaywrightTimeoutError("selector timeout")
        return None

    async def eval_on_selector_all(self, selector: str, expression: str) -> list[dict[str, object]]:
        self.eval_calls += 1
        if self.eval_error is not None:
            raise self.eval_error
        if self.items_after_wait and not self._wait_attempted:
            return []
        if self.items_after_polls and self.eval_calls <= self.items_after_polls:
            return []
        return list(self.current.get("items", []))

    async def evaluate(self, expression: str) -> str:
        if self.evaluate_error is not None:
            raise self.evaluate_error
        return self.current.get("body", "")

    async def title(self) -> str:
        if self.title_error is not None:
            raise self.title_error
        return self.current.get("title", "Авито")


@dataclass
class FlakyNavigationPage(FakePage):
    failures: int = 0
    goto_attempts: int = 0

    async def goto(self, url: str, **kwargs: object) -> FakeResponse:
        self.goto_attempts += 1
        if self.goto_attempts <= self.failures:
            self.visited.append(url)
            raise PlaywrightTimeoutError("navigation timeout")
        return await super().goto(url, **kwargs)


class ChallengeToEmptyPage(FakePage):
    async def title(self) -> str:
        if self.eval_calls < 2:
            return "Доступ ограничен: проверка безопасности"
        return "Авито"

    async def evaluate(self, expression: str) -> str:
        if self.eval_calls < 2:
            return "Нужна небольшая проверка браузера"
        return "По вашему запросу ничего не найдено"


class ChallengeToBlockedPage(FakePage):
    async def title(self) -> str:
        if self.eval_calls < 2:
            return "Доступ ограничен: проверка безопасности"
        return "Доступ ограничен: проблема с IP"

    async def evaluate(self, expression: str) -> str:
        if self.eval_calls < 2:
            return "Нужна небольшая проверка браузера"
        return "Доступ ограничен: проблема с IP"


def make_settings(
    *,
    pages: int = 1,
    pages_from: int | None = None,
    limit: int | None = None,
    challenge_timeout: float = 5.0,
    retries: int = 0,
    retry_backoff_s: float = 0.0,
    retry_backoff_factor: float = 2.0,
    retry_max_backoff_s: float = 30.0,
    retry_jitter: float = 0.0,
) -> Settings:
    return Settings(
        pages=pages,
        pages_from=pages_from,
        limit=limit,
        delay_s=0,
        timeout_s=5,
        selector_timeout_s=1,
        challenge_timeout_s=challenge_timeout,
        retries=retries,
        retry_backoff_s=retry_backoff_s,
        retry_backoff_factor=retry_backoff_factor,
        retry_max_backoff_s=retry_max_backoff_s,
        retry_jitter=retry_jitter,
    )


def card(item_id: str, price: str = "1 000 ₽") -> dict[str, object]:
    return {
        "item_id": item_id,
        "title": f"Item {item_id}",
        "href": f"/moskva/item_{item_id}",
        "price": price,
    }


async def scrape(page: FakePage, settings: Settings | None = None) -> SearchResult:
    return await scrape_pages(page, SEARCH_URL, settings or make_settings())


async def test_single_page() -> None:
    page = FakePage({SEARCH_URL: {"items": [card("1"), card("2")]}})

    result = await scrape(page)

    assert [item.item_id for item in result.listings] == ["1", "2"]
    assert result.errors == ()
    assert result.requested_pages == 1
    assert result.stop_reason == "completed"
    assert [(p.page, p.status) for p in result.pages] == [(1, "ok")]
    assert [item.item_id for item in result.pages[0].listings] == ["1", "2"]
    assert page.visited == [SEARCH_URL]
    assert page.wait_calls == 0


async def test_pagination_and_deduplication() -> None:
    page = FakePage(
        {
            SEARCH_URL: {"items": [card("1"), card("2")]},
            PAGE2_URL: {"items": [card("2"), card("3")]},
        }
    )

    result = await scrape(page, make_settings(pages=2))

    assert [item.item_id for item in result.listings] == ["1", "2", "3"]
    assert [p.status for p in result.pages] == ["ok", "ok"]
    assert [item.item_id for item in result.pages[0].listings] == ["1", "2"]
    assert [item.item_id for item in result.pages[1].listings] == ["3"]
    assert result.stop_reason == "completed"
    assert page.visited == [SEARCH_URL, PAGE2_URL]


async def test_stops_when_next_page_repeats_previous() -> None:
    page = FakePage(
        {
            SEARCH_URL: {"items": [card("1")]},
            PAGE2_URL: {"items": [card("1")]},
            PAGE3_URL: {"items": [card("2")]},
        }
    )

    result = await scrape(page, make_settings(pages=3))

    assert [item.item_id for item in result.listings] == ["1"]
    assert [p.status for p in result.pages] == ["ok", "repeated"]
    assert result.stop_reason == "repeated"
    assert page.visited == [SEARCH_URL, PAGE2_URL]


async def test_stops_on_empty_page() -> None:
    page = FakePage(
        {
            SEARCH_URL: {"items": [card("1")]},
            PAGE2_URL: {"items": [], "title": "Авито", "body": "Ничего не найдено"},
            PAGE3_URL: {"items": [card("2")]},
        }
    )

    result = await scrape(page, make_settings(pages=3))

    assert [item.item_id for item in result.listings] == ["1"]
    assert [p.status for p in result.pages] == ["ok", "empty"]
    assert result.stop_reason == "empty"
    assert result.requested_pages == 3
    assert page.visited == [SEARCH_URL, PAGE2_URL]


async def test_starts_from_pages_from_and_numbers_pages() -> None:
    page = FakePage(
        {
            f"{SEARCH_URL}&p=5": {"items": [card("5")]},
            f"{SEARCH_URL}&p=6": {"items": [card("6")]},
        }
    )

    result = await scrape(page, make_settings(pages=2, pages_from=5))

    assert [item.item_id for item in result.listings] == ["5", "6"]
    assert [(p.page, p.status) for p in result.pages] == [(5, "ok"), (6, "ok")]
    assert result.requested_pages == 2
    assert result.stop_reason == "completed"
    assert page.visited == [f"{SEARCH_URL}&p=5", f"{SEARCH_URL}&p=6"]


async def test_pages_from_overrides_url_page_parameter() -> None:
    base = f"{SEARCH_URL}&p=9"
    page = FakePage({f"{SEARCH_URL}&p=3": {"items": [card("3")]}})

    result = await scrape_pages(page, base, make_settings(pages=1, pages_from=3))

    assert [(p.page, p.status) for p in result.pages] == [(3, "ok")]
    assert result.pages[0].url == f"{SEARCH_URL}&p=3"


async def test_limit_trims_page_and_reports_limit() -> None:
    page = FakePage({SEARCH_URL: {"items": [card("1"), card("2"), card("3")]}})

    result = await scrape(page, make_settings(pages=1, limit=2))

    assert [item.item_id for item in result.listings] == ["1", "2"]
    assert [item.item_id for item in result.pages[0].listings] == ["1", "2"]
    assert result.stop_reason == "limit"
    assert result.requested_pages == 1
    assert page.visited == [SEARCH_URL]


async def test_limit_at_page_end_completes_requested_pages() -> None:
    page = FakePage({SEARCH_URL: {"items": [card("1"), card("2")]}})

    result = await scrape(page, make_settings(pages=1, limit=2))

    assert [item.item_id for item in result.listings] == ["1", "2"]
    assert result.stop_reason == "completed"
    assert page.visited == [SEARCH_URL]


async def test_limit_stops_pagination_before_next_page() -> None:
    page = FakePage(
        {
            SEARCH_URL: {"items": [card("1"), card("2")]},
            PAGE2_URL: {"items": [card("3")]},
        }
    )

    result = await scrape(page, make_settings(pages=2, limit=2))

    assert [item.item_id for item in result.listings] == ["1", "2"]
    assert len(result.pages) == 1
    assert result.stop_reason == "limit"
    assert result.requested_pages == 2
    assert page.visited == [SEARCH_URL]


async def test_limit_trims_later_page_and_drops_omitted_price_errors() -> None:
    page = FakePage(
        {
            SEARCH_URL: {"items": [card("1")]},
            PAGE2_URL: {
                "items": [
                    card("2", price="непонятно"),
                    card("3"),
                    card("4", price="непонятно"),
                ]
            },
        }
    )

    result = await scrape(page, make_settings(pages=2, limit=2))

    assert [item.item_id for item in result.listings] == ["1", "2"]
    assert [item.item_id for item in result.pages[1].listings] == ["2"]
    assert result.stop_reason == "limit"
    assert len(result.errors) == 1
    error = result.errors[0]
    assert isinstance(error, PriceError)
    assert error.item_id == "2"
    assert page.visited == [SEARCH_URL, PAGE2_URL]


async def test_limit_ignores_duplicate_listings_when_reaching_cap() -> None:
    page = FakePage(
        {
            SEARCH_URL: {"items": [card("1")]},
            PAGE2_URL: {"items": [card("1"), card("2")]},
        }
    )

    result = await scrape(page, make_settings(pages=2, limit=2))

    assert [item.item_id for item in result.listings] == ["1", "2"]
    assert result.stop_reason == "completed"
    assert page.visited == [SEARCH_URL, PAGE2_URL]


async def test_page_error_uses_actual_page_number_with_pages_from() -> None:
    page = FakePage(
        {
            f"{SEARCH_URL}&p=5": {"items": [card("5")]},
            f"{SEARCH_URL}&p=6": {"status": 500, "items": []},
        }
    )

    result = await scrape(page, make_settings(pages=2, pages_from=5))

    assert [(p.page, p.status) for p in result.pages] == [(5, "ok"), (6, "error")]
    error = result.errors[0]
    assert isinstance(error, PageError)
    assert error.page == 6
    assert error.url == f"{SEARCH_URL}&p=6"
    assert result.stop_reason == "page_error"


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

    result = await scrape(page)

    assert result.listings == ()
    assert result.errors == ()
    assert result.pages == (PageResult(page=1, url=SEARCH_URL, status="empty", listings=()),)
    assert result.stop_reason == "empty"
    assert result.requested_pages == 1
    assert page.wait_calls == 0


async def test_blocked_page_collects_page_error() -> None:
    page = FakePage(
        {SEARCH_URL: {"items": [], "title": "Доступ ограничен", "body": "Проблема с IP"}}
    )

    result = await scrape(page)

    assert result.listings == ()
    assert len(result.errors) == 1
    error = result.errors[0]
    assert isinstance(error, PageError)
    assert error.page == 1
    assert error.url == SEARCH_URL
    assert "blocked" in error.message.lower()


async def test_blocked_body_marker_skips_selector_wait() -> None:
    page = FakePage(
        {SEARCH_URL: {"items": [], "title": "Авито", "body": "Доступ ограничен: проблема с IP"}}
    )

    result = await scrape(page)

    assert len(result.errors) == 1
    assert isinstance(result.errors[0], PageError)
    assert page.wait_calls == 0


async def test_http_error_collects_page_error() -> None:
    page = FakePage({SEARCH_URL: {"status": 500, "items": []}})

    result = await scrape(page)

    assert result.listings == ()
    assert len(result.errors) == 1
    error = result.errors[0]
    assert isinstance(error, PageError)
    assert "HTTP 500" in error.message


async def test_http_403_block_page_collects_blocked_error() -> None:
    page = FakePage(
        {SEARCH_URL: {"status": 403, "items": [], "title": "Доступ ограничен", "body": ""}}
    )

    result = await scrape(page)

    assert len(result.errors) == 1
    error = result.errors[0]
    assert isinstance(error, PageError)
    assert "blocked" in error.message.lower()


async def test_http_403_ip_block_with_challenge_body_does_not_wait_challenge() -> None:
    page = FakePage(
        {
            SEARCH_URL: {
                "status": 403,
                "items": [],
                "title": "Доступ ограничен: проблема с IP",
                "body": "Нужна небольшая проверка браузера",
            }
        }
    )

    result = await scrape(page, make_settings(challenge_timeout=0.05))

    assert len(result.errors) == 1
    error = result.errors[0]
    assert isinstance(error, PageError)
    assert "blocked" in error.message.lower()
    assert page.eval_calls == 0


async def test_unknown_page_collects_parse_error() -> None:
    page = FakePage({SEARCH_URL: {"items": [], "title": "Avito", "body": "something else"}})

    result = await scrape(page)

    assert len(result.errors) == 1
    error = result.errors[0]
    assert isinstance(error, PageError)
    assert "no valid listings found" in error.message


async def test_bad_price_keeps_listing_and_collects_price_error() -> None:
    bad_card: dict[str, object] = {
        "item_id": "42",
        "title": "Broken price",
        "href": "/moskva/item_42",
        "price": "непонятно",
    }
    page = FakePage({SEARCH_URL: {"items": [bad_card]}})

    result = await scrape(page)

    assert len(result.listings) == 1
    listing = result.listings[0]
    assert listing.item_id == "42"
    assert listing.price_min is None
    assert listing.price_max is None
    assert listing.price_raw == "непонятно"
    assert len(result.errors) == 1
    error = result.errors[0]
    assert isinstance(error, PriceError)
    assert error.item_id == "42"
    assert "unrecognized price format" in error.message


async def test_price_error_does_not_stop_next_page() -> None:
    page = FakePage(
        {
            SEARCH_URL: {"items": [card("1", price="непонятно")]},
            PAGE2_URL: {"items": [card("2")]},
        }
    )

    result = await scrape(page, make_settings(pages=2))

    assert [item.item_id for item in result.listings] == ["1", "2"]
    assert [p.status for p in result.pages] == ["ok", "ok"]
    assert len(result.errors) == 1
    assert isinstance(result.errors[0], PriceError)
    assert page.visited == [SEARCH_URL, PAGE2_URL]


async def test_page_error_stops_pagination_and_keeps_partial_results() -> None:
    page = FakePage(
        {
            SEARCH_URL: {"items": [card("1")]},
            PAGE2_URL: {"status": 500, "items": []},
            PAGE3_URL: {"items": [card("3")]},
        }
    )

    result = await scrape(page, make_settings(pages=3))

    assert [item.item_id for item in result.listings] == ["1"]
    assert [(p.page, p.status) for p in result.pages] == [(1, "ok"), (2, "error")]
    assert result.stop_reason == "page_error"
    assert result.requested_pages == 3
    assert len(result.errors) == 1
    error = result.errors[0]
    assert isinstance(error, PageError)
    assert error.page == 2
    assert error.url == PAGE2_URL
    assert "HTTP 500" in error.message
    assert page.visited == [SEARCH_URL, PAGE2_URL]


async def test_selector_timeout_still_extracts_items() -> None:
    page = FakePage(
        {SEARCH_URL: {"items": [card("1")]}},
        wait_times_out=True,
        items_after_wait=True,
    )

    result = await scrape(page)

    assert [item.item_id for item in result.listings] == ["1"]
    assert page.wait_calls == 1


async def test_present_items_skip_selector_wait() -> None:
    page = FakePage(
        {SEARCH_URL: {"items": [card("1")]}},
        wait_times_out=True,
    )

    result = await scrape(page)

    assert [item.item_id for item in result.listings] == ["1"]
    assert page.wait_calls == 0


async def test_page_title_error_is_page_error() -> None:
    page = FakePage(
        {SEARCH_URL: {"items": [card("1")]}},
        title_error=PlaywrightError("page crashed"),
    )

    result = await scrape(page)

    assert len(result.errors) == 1
    error = result.errors[0]
    assert isinstance(error, PageError)
    assert "failed to read page title: page crashed" in error.message


async def test_page_evaluate_error_is_page_error() -> None:
    page = FakePage(
        {SEARCH_URL: {"items": [card("1")]}},
        evaluate_error=PlaywrightError("context destroyed"),
    )

    result = await scrape(page)

    assert len(result.errors) == 1
    error = result.errors[0]
    assert isinstance(error, PageError)
    assert "failed to read page body: context destroyed" in error.message


async def test_item_eval_error_is_page_error() -> None:
    page = FakePage(
        {SEARCH_URL: {"items": [card("1")]}},
        eval_error=PlaywrightError("context destroyed"),
    )

    result = await scrape(page)

    assert len(result.errors) == 1
    error = result.errors[0]
    assert isinstance(error, PageError)
    assert "failed to extract listings: context destroyed" in error.message


async def test_navigation_error_is_page_error() -> None:
    page = FakePage({SEARCH_URL: {"timeout": True}})

    result = await scrape(page)

    assert len(result.errors) == 1
    error = result.errors[0]
    assert isinstance(error, PageError)
    assert "navigation timeout" in error.message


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

    result = await scrape(page)

    assert [item.item_id for item in result.listings] == ["1"]
    assert result.errors == ()


async def test_challenge_polls_until_items_appear() -> None:
    page = FakePage(
        {
            SEARCH_URL: {
                "status": 439,
                "items": [card("1")],
                "title": "Доступ ограничен: проверка безопасности",
                "body": "Нужна небольшая проверка браузера",
            }
        },
        items_after_polls=1,
    )

    result = await scrape(page, make_settings(challenge_timeout=0.05))

    assert [item.item_id for item in result.listings] == ["1"]
    assert page.eval_calls == 2


async def test_challenge_resolving_to_empty_search_returns_empty() -> None:
    page = ChallengeToEmptyPage(
        {
            SEARCH_URL: {
                "status": 439,
                "items": [],
                "title": "Доступ ограничен: проверка безопасности",
                "body": "Нужна небольшая проверка браузера",
            }
        }
    )

    result = await scrape(page, make_settings(challenge_timeout=0.05))

    assert result.listings == ()
    assert result.errors == ()
    assert result.pages == (PageResult(page=1, url=SEARCH_URL, status="empty", listings=()),)
    assert result.stop_reason == "empty"


async def test_challenge_resolving_to_block_fails_without_waiting_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(scraper, "CHALLENGE_POLL_S", 0.1)
    page = ChallengeToBlockedPage(
        {
            SEARCH_URL: {
                "status": 439,
                "items": [],
                "title": "Доступ ограничен: проверка безопасности",
                "body": "Нужна небольшая проверка браузера",
            }
        }
    )

    result = await scrape(page, make_settings(challenge_timeout=5.0))

    assert len(result.errors) == 1
    error = result.errors[0]
    assert isinstance(error, PageError)
    assert "blocked" in error.message.lower()
    assert page.eval_calls == 2


async def test_challenge_timeout_collects_page_error() -> None:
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

    result = await scrape(page, make_settings(challenge_timeout=0.05))

    assert len(result.errors) == 1
    error = result.errors[0]
    assert isinstance(error, PageError)
    assert "blocked" in error.message.lower()


async def test_retries_transient_navigation_error_and_succeeds() -> None:
    page = FlakyNavigationPage(
        {SEARCH_URL: {"items": [card("1")]}},
        failures=1,
    )

    result = await scrape(
        page,
        make_settings(retries=1, retry_backoff_s=0.0, retry_jitter=0.0),
    )

    assert [item.item_id for item in result.listings] == ["1"]
    assert result.errors == ()
    assert page.goto_attempts == 2


async def test_retries_exhausted_collects_page_error() -> None:
    page = FlakyNavigationPage(
        {SEARCH_URL: {"items": [card("1")]}},
        failures=5,
    )

    result = await scrape(
        page,
        make_settings(retries=2, retry_backoff_s=0.0, retry_jitter=0.0),
    )

    assert result.listings == ()
    assert len(result.errors) == 1
    assert isinstance(result.errors[0], PageError)
    assert page.goto_attempts == 3


async def test_http_5xx_is_retried() -> None:
    page = FakePage({SEARCH_URL: {"status": 500, "items": []}})

    result = await scrape(
        page,
        make_settings(retries=2, retry_backoff_s=0.0, retry_jitter=0.0),
    )

    assert len(result.errors) == 1
    assert isinstance(result.errors[0], PageError)
    assert len(page.visited) == 3


async def test_http_404_is_not_retried() -> None:
    page = FakePage({SEARCH_URL: {"status": 404, "items": []}})

    result = await scrape(
        page,
        make_settings(retries=2, retry_backoff_s=0.0, retry_jitter=0.0),
    )

    assert len(result.errors) == 1
    assert len(page.visited) == 1


async def test_page_parse_error_is_retried() -> None:
    page = FakePage({SEARCH_URL: {"items": [], "title": "Avito", "body": "something else"}})

    result = await scrape(
        page,
        make_settings(retries=2, retry_backoff_s=0.0, retry_jitter=0.0),
    )

    assert len(result.errors) == 1
    assert len(page.visited) == 3


async def test_blocked_error_is_not_retried() -> None:
    page = FakePage(
        {SEARCH_URL: {"items": [], "title": "Доступ ограничен", "body": "Проблема с IP"}}
    )

    result = await scrape(
        page,
        make_settings(retries=2, retry_backoff_s=0.0, retry_jitter=0.0),
    )

    assert len(result.errors) == 1
    assert len(page.visited) == 1


def test_retry_delay_uses_exponential_backoff_and_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = make_settings(
        retries=5,
        retry_backoff_s=1.0,
        retry_backoff_factor=2.0,
        retry_max_backoff_s=5.0,
        retry_jitter=0.0,
    )

    assert [_retry_delay(settings, attempt) for attempt in range(1, 6)] == [
        1.0,
        2.0,
        4.0,
        5.0,
        5.0,
    ]

    jittered = make_settings(
        retries=5,
        retry_backoff_s=1.0,
        retry_backoff_factor=2.0,
        retry_max_backoff_s=5.0,
        retry_jitter=0.5,
    )
    monkeypatch.setattr(scraper._RNG, "uniform", lambda low, high: high)

    assert _retry_delay(jittered, 1) == 1.5
    assert _retry_delay(jittered, 3) == 5.0


async def test_parse_search_opens_and_closes_page(monkeypatch: pytest.MonkeyPatch) -> None:
    closed = False

    class ClosingPage(FakePage):
        async def close(self) -> None:
            nonlocal closed
            closed = True

    class FakeBrowser:
        async def new_page(self) -> ClosingPage:
            return ClosingPage({SEARCH_URL: {"items": [card("1")]}})

    @asynccontextmanager
    async def fake_open_browser(settings: Settings) -> AsyncGenerator[FakeBrowser]:
        yield FakeBrowser()

    monkeypatch.setattr(scraper, "open_browser", fake_open_browser)

    result = await parse_search(SEARCH_URL, make_settings())

    assert [item.item_id for item in result.listings] == ["1"]
    assert closed is True


async def test_parse_search_wraps_new_page_error_and_redacts_proxy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FailingBrowser:
        async def new_page(self) -> FakePage:
            raise PlaywrightError("failed socks5://proxyuser:s3cr3t@127.0.0.1:1080")

    @asynccontextmanager
    async def fake_open_browser(settings: Settings) -> AsyncGenerator[FailingBrowser]:
        yield FailingBrowser()

    monkeypatch.setattr(scraper, "open_browser", fake_open_browser)
    settings = make_settings().model_copy(
        update={"proxy": ProxyConfig.parse("socks5://proxyuser:s3cr3t@127.0.0.1:1080")}
    )

    with pytest.raises(BrowserError) as exc_info:
        await parse_search(SEARCH_URL, settings)

    message = str(exc_info.value)
    assert message.startswith("failed to open browser page:")
    assert "proxyuser" not in message
    assert "s3cr3t" not in message
