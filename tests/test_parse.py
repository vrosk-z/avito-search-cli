from __future__ import annotations

import pytest

from avito_search_cli.errors import InvalidUrlError
from avito_search_cli.models import ParsedPrice, Seller
from avito_search_cli.parse import (
    extract_item_id,
    is_blocked_page,
    is_challenge_page,
    is_empty_search_page,
    listings_from_raw,
    page_start,
    page_url,
    parse_price,
    validate_search_url,
)

HREF = "/moskva/telefony/iphone_17_256_gb_sim_esim_7789350181?context=test"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("55 000 ₽", ParsedPrice(55000, 55000)),
        ("55\u00a0000\u00a0₽", ParsedPrice(55000, 55000)),
        ("55000", ParsedPrice(55000, 55000)),
        ("1 200 руб.", ParsedPrice(1200, 1200)),
        ("1 200 р.", ParsedPrice(1200, 1200)),
        ("Цена: 55 000 ₽", ParsedPrice(55000, 55000)),
        ("от 1 000 ₽", ParsedPrice(1000, None)),
        ("от1 000 ₽", ParsedPrice(1000, None)),
        ("от 0", ParsedPrice(0, None)),
        ("от 1,2 млн ₽", ParsedPrice(1_200_000, None)),
        ("1,2 млн ₽", ParsedPrice(1_200_000, 1_200_000)),
        ("1.2 млн ₽", ParsedPrice(1_200_000, 1_200_000)),
        ("1,2 млн. руб.", ParsedPrice(1_200_000, 1_200_000)),
        ("2 млн ₽", ParsedPrice(2_000_000, 2_000_000)),
        ("2,5 тыс. ₽", ParsedPrice(2500, 2500)),
        ("2,5к ₽", ParsedPrice(2500, 2500)),
        ("25 тысяч рублей", ParsedPrice(25_000, 25_000)),
        ("3 млрд ₽", ParsedPrice(3_000_000_000, 3_000_000_000)),
        ("до 5 000 ₽", ParsedPrice(0, 5000)),
        ("до5000", ParsedPrice(0, 5000)),
        ("от 1 000 до 5 000 ₽", ParsedPrice(1000, 5000)),
        ("от 1 млн до 2 млн ₽", ParsedPrice(1_000_000, 2_000_000)),
        ("1 000-5 000 ₽", ParsedPrice(1000, 5000)),
        ("1 000 — 5 000 ₽", ParsedPrice(1000, 5000)),
        ("от 0 до 5 000 ₽", ParsedPrice(0, 5000)),
        ("1 200 ₽/мес", ParsedPrice(1200, 1200, unit="month")),
        ("1 200 руб. в месяц", ParsedPrice(1200, 1200, unit="month")),
        ("1 200 ₽ за месяц", ParsedPrice(1200, 1200, unit="month")),
        ("500 ₽/сутки", ParsedPrice(500, 500, unit="day")),
        ("300 ₽ в час", ParsedPrice(300, 300, unit="hour")),
        ("100 ₽/кг", ParsedPrice(100, 100, unit="kg")),
        ("15 000 ₽ за шт.", ParsedPrice(15_000, 15_000, unit="item")),
        ("15 000 ₽ за штуку", ParsedPrice(15_000, 15_000, unit="item")),
        ("14 990 ₽ за погонный метр", ParsedPrice(14_990, 14_990, unit="linear_meter")),
        ("2 500 ₽/кв.м", ParsedPrice(2500, 2500, unit="square_meter")),
        ("10 000 ₽ за м²", ParsedPrice(10_000, 10_000, unit="square_meter")),
        ("5 000 ₽/куб.м", ParsedPrice(5000, 5000, unit="cubic_meter")),
        ("50 ₽/км", ParsedPrice(50, 50, unit="km")),
        ("10 000 ₽ в неделю", ParsedPrice(10_000, 10_000, unit="week")),
        ("120 000 ₽ в год", ParsedPrice(120_000, 120_000, unit="year")),
        ("55 000 ₽, возможен торг", ParsedPrice(55_000, 55_000)),
        ("55 000 ₽ (торг)", ParsedPrice(55_000, 55_000)),
        ("55 000 ₽ - торг", ParsedPrice(55_000, 55_000)),
        ("150 000 ₽ за всё", ParsedPrice(150_000, 150_000)),
        ("от 2 000 ₽ за всё", ParsedPrice(2000, None)),
        ("28 000 ₽ за комплект", ParsedPrice(28_000, 28_000)),
        ("от 1 200 ₽/мес", ParsedPrice(1200, None, unit="month")),
        ("до 1 200 ₽/мес", ParsedPrice(0, 1200, unit="month")),
        ("от 1 000 до 5 000 ₽/мес", ParsedPrice(1000, 5000, unit="month")),
        ("Бесплатно", ParsedPrice(0, 0)),
        ("бесплатно", ParsedPrice(0, 0)),
        ("0 ₽", ParsedPrice(0, 0)),
        ("100,5 ₽", ParsedPrice(101, 101)),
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
    assert parse_price(value) == ParsedPrice(None, None)


@pytest.mark.parametrize(
    "value",
    [
        "1,2,3 млн ₽",
        "1 2",
        "abc",
        "1 000 ₽/мес2",
        "10 00 ₽",
        "договорная 1000",
        "от 5 000 до 1 000 ₽",
        "до 5 000 до 6 000 ₽",
    ],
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

    listings, errors = listings_from_raw(raw)

    assert errors == []
    assert [item.item_id for item in listings] == ["7789350181", "7991366385"]
    first = listings[0]
    assert first.title == "iPhone 17"
    assert first.price_min == 55000
    assert first.price_max == 55000
    assert first.price_unit is None
    assert first.price_raw == "55 000 ₽"
    assert first.url == f"https://www.avito.ru{HREF}"
    assert listings[1].price_min is None
    assert listings[1].price_max is None
    assert listings[1].price_raw == "Цена не указана"


def test_listings_from_raw_keeps_ranges_and_units() -> None:
    raw = [
        {
            "item_id": "1",
            "title": "Аренда",
            "href": "/moskva/item_1",
            "price": "от 1,2 млн ₽/мес",
        },
        {
            "item_id": "2",
            "title": "Бюджет",
            "href": "/moskva/item_2",
            "price": "до 5 000 ₽",
        },
    ]

    listings, errors = listings_from_raw(raw)

    assert errors == []
    assert listings[0].price_min == 1_200_000
    assert listings[0].price_max is None
    assert listings[0].price_unit == "month"
    assert listings[1].price_min == 0
    assert listings[1].price_max == 5000


def test_listings_from_raw_keeps_bad_price_with_raw_and_error() -> None:
    raw = [
        {
            "item_id": "42",
            "title": "Broken price",
            "href": "/moskva/item_42",
            "price": "непонятно",
        }
    ]

    listings, errors = listings_from_raw(raw)

    assert len(listings) == 1
    assert listings[0].item_id == "42"
    assert listings[0].price_min is None
    assert listings[0].price_max is None
    assert listings[0].price_raw == "непонятно"
    assert len(errors) == 1
    assert errors[0].item_id == "42"
    assert errors[0].url == "https://www.avito.ru/moskva/item_42"
    assert "unrecognized price format" in errors[0].message


def test_listings_from_raw_keeps_card_fields() -> None:
    raw = [
        {
            "item_id": "1",
            "title": "iPhone 17",
            "href": "/moskva/item_1",
            "price": "55 000 ₽",
            "location": "Багратионовская, 6–10 мин.",
            "params": "Новый, 6.9″",
            "description_preview": "Короткое описание",
            "photos": [
                "https://c90.img.avito.st/image/1",
                "https://c90.img.avito.st/image/1",
                "https://evil.example/photo",
                "http://c90.img.avito.st/image/2",
            ],
            "seller_name": "AppleStorry",
            "seller_url": "/brands/i177740060?iid=1&src=search_seller_info",
            "seller_rating": "5,0",
            "seller_reviews": "2 843 отзыва",
            "seller_badges": ["Реквизиты проверены", "яПомогаю", "Реквизиты проверены"],
            "date_text": "3 дня назад",
            "old_price": "120 890 ₽",
            "discount": " −5% ",
        }
    ]

    listings, errors = listings_from_raw(raw)

    assert errors == []
    listing = listings[0]
    assert listing.location == "Багратионовская, 6–10 мин."
    assert listing.params == "Новый, 6.9″"
    assert listing.description_preview == "Короткое описание"
    assert listing.photos == ("https://c90.img.avito.st/image/1",)
    assert listing.seller == Seller(
        name="AppleStorry",
        url="https://www.avito.ru/brands/i177740060",
        rating=5.0,
        reviews=2843,
        badges=("Реквизиты проверены", "яПомогаю"),
    )
    assert listing.date_text == "3 дня назад"
    assert listing.old_price == 120890
    assert listing.old_price_raw == "120 890 ₽"
    assert listing.discount == "−5%"


def test_listings_from_raw_reports_bad_old_price_and_keeps_raw() -> None:
    raw = [
        {
            "item_id": "1",
            "title": "Item",
            "href": "/moskva/item_1",
            "price": "1 000 ₽",
            "old_price": "непонятно",
        }
    ]

    listings, errors = listings_from_raw(raw)

    assert listings[0].old_price is None
    assert listings[0].old_price_raw == "непонятно"
    assert len(errors) == 1
    assert "old price" in errors[0].message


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

    listings, errors = listings_from_raw(raw)

    assert errors == []
    assert [item.item_id for item in listings] == ["3"]
    assert listings[0].url == "https://www.avito.ru/moskva/item_3"


def test_listings_from_raw_rejects_urls_with_credentials_or_unsafe_ports() -> None:
    raw = [
        {
            "item_id": "1",
            "title": "Credentials",
            "href": "https://user:pass@avito.ru/moskva/item_1",
            "price": "1",
        },
        {
            "item_id": "2",
            "title": "Custom port",
            "href": "https://avito.ru:8443/moskva/item_2",
            "price": "1",
        },
        {
            "item_id": "3",
            "title": "Broken port",
            "href": "https://avito.ru:bad/moskva/item_3",
            "price": "1",
        },
        {
            "item_id": "4",
            "title": "Valid",
            "href": "/moskva/item_4",
            "price": "1",
            "photos": [
                "https://user:pass@c90.img.avito.st/image/1",
                "https://c90.img.avito.st:8443/image/2",
                "https://c90.img.avito.st:bad/image/3",
                "https://c90.img.avito.st/image/4",
            ],
        },
        {
            "item_id": "5",
            "title": "Seller credentials",
            "href": "/moskva/item_5",
            "price": "1",
            "seller_name": "Seller",
            "seller_url": "https://user:pass@avito.ru/brands/1",
        },
    ]

    listings, errors = listings_from_raw(raw)

    assert errors == []
    assert [item.item_id for item in listings] == ["4", "5"]
    assert listings[0].photos == ("https://c90.img.avito.st/image/4",)
    assert listings[1].seller is not None
    assert listings[1].seller.url is None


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
        "https://avito.ru:abc/",
        "https://[::1/",
    ],
)
def test_validate_search_url_rejects(url: str) -> None:
    with pytest.raises(InvalidUrlError):
        validate_search_url(url)


def test_page_url() -> None:
    base = "https://www.avito.ru/moskva?q=iphone"
    assert page_start(base) == 1
    assert page_start("https://www.avito.ru/moskva?p=3&q=iphone") == 3
    assert page_start("https://www.avito.ru/moskva?p=3&q=iphone", override=7) == 7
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
    assert page_url(base, 1, start_page=5) == "https://www.avito.ru/moskva?q=iphone&p=5"
    assert page_url(base, 2, start_page=5) == "https://www.avito.ru/moskva?q=iphone&p=6"
    assert (
        page_url("https://www.avito.ru/moskva?p=3&q=iphone", 1, start_page=5)
        == "https://www.avito.ru/moskva?q=iphone&p=5"
    )
    with pytest.raises(ValueError):
        page_url(base, 0)
    with pytest.raises(ValueError):
        page_start(base, override=0)


def test_page_state_markers() -> None:
    assert is_blocked_page("Доступ ограничен", "Проблема с IP")
    assert not is_blocked_page("Авито — Объявления", "iPhone 17 55 000 ₽")
    assert is_challenge_page("Доступ ограничен: проверка безопасности", "")
    assert is_challenge_page("Авито", "Нужна небольшая проверка браузера")
    assert not is_challenge_page("Авито — Объявления", "iPhone 17 55 000 ₽")
    assert is_empty_search_page("Авито", "По вашему запросу ничего не найдено")
    assert not is_empty_search_page("Авито", "iPhone 17")
