from __future__ import annotations

import pytest

from avito_watch_bot.errors import InvalidUrlError
from avito_watch_bot.parse import (
    extract_item_id,
    is_blocked_page,
    is_challenge_page,
    is_empty_search_page,
    listings_from_raw,
    page_url,
    parse_price,
    validate_search_url,
)

HREF = "/moskva/telefony/iphone_17_256_gb_sim_esim_7789350181?context=test"


def test_parse_price_accepts_avito_formats() -> None:
    assert parse_price("55 000 ₽") == 55000
    assert parse_price("55\u00a0000\u00a0₽") == 55000
    assert parse_price("55000") == 55000
    assert parse_price("от 1 000 ₽") == 1000
    assert parse_price("1 200 руб.") == 1200


def test_parse_price_returns_none_when_not_listed() -> None:
    assert parse_price("Цена не указана") is None
    assert parse_price("") is None
    assert parse_price(None) is None


@pytest.mark.parametrize("value", ["1,2 млн ₽", "12.5", "договорная"])
def test_parse_price_rejects_unknown_formats(value: str) -> None:
    with pytest.raises(ValueError):
        parse_price(value)


def test_extract_item_id() -> None:
    assert extract_item_id(HREF) == "7789350181"
    assert extract_item_id("/category/item_987654321?slocation=1") == "987654321"
    assert extract_item_id("/category/telefony") is None
    assert extract_item_id("") is None


def test_listings_from_raw_skips_broken_and_duplicates() -> None:
    raw = [
        {"item_id": "7789350181", "title": "iPhone 17", "href": HREF, "price": "55 000 ₽"},
        {"item_id": "", "title": "iPhone 17", "href": HREF, "price": "55 000 ₽"},
        {"item_id": "", "title": "", "href": HREF, "price": "1"},
        {"item_id": "", "title": "Без ссылки", "href": "", "price": "1"},
        {
            "item_id": "",
            "title": "iPhone 14",
            "href": "/moskva/item_7991366385",
            "price": "Цена не указана",
        },
    ]

    listings = listings_from_raw(raw)

    assert [item.item_id for item in listings] == ["7789350181", "7991366385"]
    first = listings[0]
    assert first.title == "iPhone 17"
    assert first.price == 55000
    assert first.url == f"https://www.avito.ru{HREF}"
    assert listings[1].price is None


def test_listings_from_raw_reports_bad_price() -> None:
    raw = [{"item_id": "1", "title": "Item", "href": "/moskva/item_1", "price": "1,2 млн ₽"}]
    with pytest.raises(ValueError, match="item 1"):
        listings_from_raw(raw)


def test_validate_search_url() -> None:
    assert (
        validate_search_url("http://AVITO.ru/moskva?q=iphone#top")
        == "https://avito.ru/moskva?q=iphone"
    )
    assert (
        validate_search_url("https://www.avito.ru/moskva?q=iphone")
        == "https://www.avito.ru/moskva?q=iphone"
    )


@pytest.mark.parametrize(
    "url",
    [
        "ftp://www.avito.ru/moskva",
        "https://evil-avito.ru/moskva",
        "https://avito.ru.evil.com/",
        "not-a-url",
        "https://user:pass@avito.ru/",
        "https://avito.ru:8443/",
    ],
)
def test_validate_search_url_rejects(url: str) -> None:
    with pytest.raises(InvalidUrlError):
        validate_search_url(url)


def test_page_url() -> None:
    base = "https://www.avito.ru/moskva?q=iphone"
    assert page_url(base, 1) == base
    assert page_url(base, 2) == "https://www.avito.ru/moskva?q=iphone&p=2"
    assert (
        page_url("https://www.avito.ru/moskva?p=3&q=iphone", 1)
        == "https://www.avito.ru/moskva?q=iphone&p=3"
    )
    assert (
        page_url("https://www.avito.ru/moskva?p=3&q=iphone", 2)
        == "https://www.avito.ru/moskva?q=iphone&p=4"
    )
    with pytest.raises(ValueError):
        page_url(base, 0)


def test_page_state_markers() -> None:
    assert is_blocked_page("Доступ ограничен", "Проблема с IP")
    assert not is_blocked_page("Авито — Объявления", "iPhone 17 55 000 ₽")
    assert is_challenge_page("Доступ ограничен: проверка безопасности", "")
    assert is_challenge_page("Авито", "Нужна небольшая проверка браузера")
    assert not is_challenge_page("Авито — Объявления", "iPhone 17 55 000 ₽")
    assert is_empty_search_page("Авито", "По вашему запросу ничего не найдено")
    assert not is_empty_search_page("Авито", "iPhone 17")
