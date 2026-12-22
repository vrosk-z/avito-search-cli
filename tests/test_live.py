"""Opt-in live test against the real Avito search page."""

from __future__ import annotations

import json
from urllib.parse import urlsplit

import pytest

from avito_search_cli.config import Settings
from avito_search_cli.models import FatalError, PageError, PriceError, SearchResult
from avito_search_cli.output import render_result
from avito_search_cli.parse import PRICE_UNITS
from avito_search_cli.scraper import parse_search

pytestmark = pytest.mark.live

LIVE_URL = "https://www.avito.ru/moskva?q=iphone"
_PAGE_STATUSES = frozenset({"ok", "empty", "repeated", "error"})
_STOP_REASONS = frozenset({"completed", "empty", "repeated", "page_error", "fatal"})
_ENVIRONMENT_ERROR_PREFIXES = (
    "Avito blocked the request",
    "failed to load",
    "HTTP 403",
    "HTTP 408",
    "HTTP 429",
    "HTTP 5",
)


def _is_environment_error(error: PageError) -> bool:
    return error.message.startswith(_ENVIRONMENT_ERROR_PREFIXES)


def _validate_result(result: SearchResult) -> list[str]:
    problems: list[str] = []
    for page in result.pages:
        parsed_page_url = urlsplit(page.url)
        page_host = (parsed_page_url.hostname or "").lower()
        if parsed_page_url.scheme != "https" or (
            page_host != "avito.ru" and not page_host.endswith(".avito.ru")
        ):
            problems.append(f"page {page.page}: invalid url {page.url!r}")
        if page.status not in _PAGE_STATUSES:
            problems.append(f"page {page.page}: unknown status {page.status!r}")
    if result.stop_reason not in _STOP_REASONS:
        problems.append(f"unknown stop_reason {result.stop_reason!r}")
    for listing in result.listings:
        prefix = f"item {listing.item_id!r}: "
        if not listing.item_id.isdigit():
            problems.append(prefix + "item_id is not numeric")
        if not listing.title.strip():
            problems.append(prefix + "title is empty")
        parsed_url = urlsplit(listing.url)
        host = (parsed_url.hostname or "").lower()
        if parsed_url.scheme != "https" or (host != "avito.ru" and not host.endswith(".avito.ru")):
            problems.append(prefix + f"invalid url {listing.url!r}")
        if listing.price_min is not None and listing.price_min < 0:
            problems.append(prefix + f"negative price_min {listing.price_min}")
        if listing.price_max is not None and listing.price_max < 0:
            problems.append(prefix + f"negative price_max {listing.price_max}")
        if listing.price_min is None and listing.price_max is not None:
            problems.append(prefix + "price_max is set without price_min")
        if (
            listing.price_min is not None
            and listing.price_max is not None
            and listing.price_min > listing.price_max
        ):
            problems.append(
                prefix + f"price_min {listing.price_min} exceeds price_max {listing.price_max}"
            )
        if listing.price_unit is not None and listing.price_unit not in PRICE_UNITS:
            problems.append(prefix + f"unknown price_unit {listing.price_unit!r}")
        if (
            listing.price_min is None
            and listing.price_max is None
            and not listing.price_raw.strip()
        ):
            problems.append(prefix + "unpriced listing has empty price_raw")
        for photo in listing.photos:
            parsed_photo = urlsplit(photo)
            photo_host = (parsed_photo.hostname or "").lower()
            if parsed_photo.scheme != "https" or (
                photo_host != "avito.ru"
                and not photo_host.endswith(".avito.ru")
                and photo_host != "avito.st"
                and not photo_host.endswith(".avito.st")
            ):
                problems.append(prefix + f"invalid photo url {photo!r}")
        if listing.seller is not None:
            seller = listing.seller
            if seller.rating is not None and not 0 <= seller.rating <= 5:
                problems.append(prefix + f"invalid seller rating {seller.rating}")
            if seller.reviews is not None and seller.reviews < 0:
                problems.append(prefix + f"invalid seller reviews {seller.reviews}")
            if seller.url is not None:
                parsed_seller = urlsplit(seller.url)
                seller_host = (parsed_seller.hostname or "").lower()
                if parsed_seller.scheme != "https" or (
                    seller_host != "avito.ru" and not seller_host.endswith(".avito.ru")
                ):
                    problems.append(prefix + f"invalid seller url {seller.url!r}")
        if listing.old_price is not None and listing.old_price < 0:
            problems.append(prefix + f"negative old_price {listing.old_price}")
    for error in result.errors:
        if isinstance(error, PriceError):
            problems.append(f"price error item {error.item_id}: {error.message}")
        elif isinstance(error, PageError):
            problems.append(f"page error page {error.page} {error.url}: {error.message}")
        elif isinstance(error, FatalError):
            problems.append(f"fatal error: {error.message}")
    return problems


@pytest.mark.timeout(240)
async def test_live_iphone_search_is_valid() -> None:
    settings = Settings(pages=1, delay_s=0)
    result = await parse_search(LIVE_URL, settings)
    environment_errors = [
        error
        for error in result.errors
        if isinstance(error, PageError) and _is_environment_error(error)
    ]
    if environment_errors:
        pytest.skip(f"Avito blocked or network failed: {environment_errors[0].message}")
    assert result.listings, "live search returned no listings and no environment error"
    assert any(listing.location for listing in result.listings), "no locations extracted"
    assert any(listing.params for listing in result.listings), "no params extracted"
    assert any(listing.description_preview for listing in result.listings), (
        "no description previews extracted"
    )
    assert any(listing.photos for listing in result.listings), "no photos extracted"
    assert any(listing.seller is not None for listing in result.listings), (
        "no seller info extracted"
    )
    problems = _validate_result(result)
    payload = json.loads(render_result(result, "json"))
    assert set(payload) == {"requested_pages", "stop_reason", "pages", "errors"}
    assert payload["requested_pages"] == settings.pages
    assert not problems, "live validation failed:\n" + "\n".join(problems[:20])
