from __future__ import annotations

import pytest

from avito_search_cli.errors import InvalidUrlError
from avito_search_cli.models import ParsedPrice
from avito_search_cli.parse import (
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


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("55 000 ₽", ParsedPrice(55000)),
        ("55\u00a0000\u00a0₽", ParsedPrice(55000)),
        ("55000", ParsedPrice(55000)),
        ("1 200 руб.", ParsedPrice(1200)),
        ("1 200 р.", ParsedPrice(1200)),
        ("Цена: 55 000 ₽", ParsedPrice(55000)),
        ("от 1 000 ₽", ParsedPrice(1000, is_from=True)),
        ("от1 000 ₽", ParsedPrice(1000, is_from=True)),
        ("от 1,2 млн ₽", ParsedPrice(1_200_000, is_from=True)),
        ("1,2 млн ₽", ParsedPrice(1_200_000)),
        ("1.2 млн ₽", ParsedPrice(1_200_000)),
        ("1,2 млн. руб.", ParsedPrice(1_200_000)),
        ("2 млн ₽", ParsedPrice(2_000_000)),
        ("2,5 тыс. ₽", ParsedPrice(2500)),
        ("2,5к ₽", ParsedPrice(2500)),
        ("25 тысяч рублей", ParsedPrice(25_000)),
        ("3 млрд ₽", ParsedPrice(3_000_000_000)),
        ("1 200 ₽/мес", ParsedPrice(1200, unit="month")),
        ("1 200 руб. в месяц", ParsedPrice(1200, unit="month")),
        ("1 200 ₽ за месяц", ParsedPrice(1200, unit="month")),
        ("500 ₽/сутки", ParsedPrice(500, unit="day")),
        ("300 ₽ в час", ParsedPrice(300, unit="hour")),
        ("100 ₽/кг", ParsedPrice(100, unit="kg")),
        ("15 000 ₽ за шт.", ParsedPrice(15_000, unit="item")),
        ("15 000 ₽ за штуку", ParsedPrice(15_000, unit="item")),
        ("50 ₽/км", ParsedPrice(50, unit="km")),
        ("10 000 ₽ в неделю", ParsedPrice(10_000, unit="week")),
        ("120 000 ₽ в год", ParsedPrice(120_000, unit="year")),
        ("55 000 ₽, возможен торг", ParsedPrice(55_000)),
        ("55 000 ₽ (торг)", ParsedPrice(55_000)),
        ("55 000 ₽ - торг", ParsedPrice(55_000)),
        ("от 1 200 ₽/мес", ParsedPrice(1200, is_from=True, unit="month")),
        ("Бесплатно", ParsedPrice(0)),
        ("бесплатно", ParsedPrice(0)),
        ("0 ₽", ParsedPrice(0)),
        ("100,5 ₽", ParsedPrice(101)),
    ],
)
def test_parse_price_normalizes_russian_formats(value: str, expected: ParsedPrice) -> None:
    assert parse_price(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        "",
        None,
        "Цена не указана",
        "Цена не указана.",
        "Договорная",
        "Цена договорная",
        "Договорная (торг)",
        "Нет цены",
        "Обмен",
        "Возможен обмен",
        "Торг",
        "По договорённости",
        "Уточняйте",
        "Цена по запросу",
        "Без цены",
    ],
)
def test_parse_price_returns_none_for_missing_price(value: str | None) -> None:
    assert parse_price(value) == ParsedPrice(None)


@pytest.mark.parametrize(
    "value",
    ["1,2,3 млн ₽", "1 2", "abc", "1 000 ₽/мес2", "10 00 ₽", "договорная 1000", "до 5 000 ₽"],
)
def test_parse_price_rejects_unknown_formats(value: str) -> None:
    with pytest.raises(ValueError):
        parse_price(value)


def test_extract_item_id() -> None:
    assert extract_item_id(HREF) == "7789350181"
    assert extract_item_id("/category/item_987654321?slocation=1") == "987654321"
    assert extract_item_id("/moskva/telefony/iphone_7789350181?context=_999") == "7789350181"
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
    assert first.price_is_from is False
    assert first.price_unit is None
    assert first.url == f"https://www.avito.ru{HREF}"
    assert listings[1].price is None


def test_listings_from_raw_keeps_price_flags_and_units() -> None:
    raw = [
        {
            "item_id": "1",
            "title": "Аренда",
            "href": "/moskva/item_1",
            "price": "от 1,2 млн ₽/мес",
        }
    ]

    listings = listings_from_raw(raw)

    assert listings[0].price == 1_200_000
    assert listings[0].price_is_from is True
    assert listings[0].price_unit == "month"


def test_listings_from_raw_rejects_external_links() -> None:
    raw = [
        {"item_id": "1", "title": "External", "href": "https://evil.example/item_1", "price": "1"},
        {"item_id": "2", "title": "Protocol", "href": "//evil.example/item_2", "price": "1"},
        {
            "item_id": "3",
            "title": "Avito absolute",
            "href": "http://www.avito.ru/moskva/item_3",
            "price": "1",
        },
    ]

    listings = listings_from_raw(raw)

    assert [item.item_id for item in listings] == ["3"]
    assert listings[0].url == "https://www.avito.ru/moskva/item_3"


def test_listings_from_raw_reports_bad_price() -> None:
    raw = [{"item_id": "1", "title": "Item", "href": "/moskva/item_1", "price": "непонятно"}]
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
