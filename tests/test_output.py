from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest

from avito_search_cli.models import (
    FatalError,
    Listing,
    PageError,
    PageResult,
    PriceError,
    SearchResult,
    Seller,
)
from avito_search_cli.output import render_result, write_output

LISTING = Listing(
    item_id="1",
    title="=2+2",
    price_min=1200,
    price_max=1200,
    price_unit="month",
    price_raw="1 200 ₽/мес",
    url="https://www.avito.ru/moskva/item_1",
    location="Багратионовская, 6–10 мин.",
    params="Новый, 6.9″",
    description_preview="Короткое описание",
    photos=("https://c90.img.avito.st/image/1",),
    seller=Seller(
        name="AppleStorry",
        url="https://www.avito.ru/brands/i177740060",
        rating=5.0,
        reviews=2843,
        badges=("Реквизиты проверены",),
    ),
    date_text="3 дня назад",
    old_price=120890,
    old_price_raw="120 890 ₽",
    discount="−5%",
)


def test_json_envelope_contains_pages_and_errors() -> None:
    result = SearchResult(
        pages=(
            PageResult(
                page=1,
                url="https://www.avito.ru/moskva?q=iphone",
                status="ok",
                listings=(LISTING,),
            ),
            PageResult(
                page=2,
                url="https://www.avito.ru/moskva?q=iphone&p=2",
                status="error",
                listings=(),
            ),
        ),
        errors=(
            PriceError(item_id="2", url="https://www.avito.ru/moskva/item_2", message="bad"),
            PageError(page=2, url="https://www.avito.ru/moskva?p=2", message="HTTP 500"),
            FatalError("boom"),
        ),
        requested_pages=3,
        stop_reason="page_error",
    )

    payload = json.loads(render_result(result, "json"))

    assert payload == {
        "requested_pages": 3,
        "stop_reason": "page_error",
        "pages": [
            {
                "page": 1,
                "url": "https://www.avito.ru/moskva?q=iphone",
                "status": "ok",
                "listings": [
                    {
                        "item_id": "1",
                        "title": "=2+2",
                        "price_min": 1200,
                        "price_max": 1200,
                        "price_unit": "month",
                        "price_raw": "1 200 ₽/мес",
                        "url": "https://www.avito.ru/moskva/item_1",
                        "location": "Багратионовская, 6–10 мин.",
                        "params": "Новый, 6.9″",
                        "description_preview": "Короткое описание",
                        "photos": ["https://c90.img.avito.st/image/1"],
                        "seller": {
                            "name": "AppleStorry",
                            "url": "https://www.avito.ru/brands/i177740060",
                            "rating": 5.0,
                            "reviews": 2843,
                            "badges": ["Реквизиты проверены"],
                        },
                        "date_text": "3 дня назад",
                        "old_price": 120890,
                        "old_price_raw": "120 890 ₽",
                        "discount": "−5%",
                    }
                ],
            },
            {
                "page": 2,
                "url": "https://www.avito.ru/moskva?q=iphone&p=2",
                "status": "error",
                "listings": [],
            },
        ],
        "errors": [
            {
                "type": "price",
                "item_id": "2",
                "url": "https://www.avito.ru/moskva/item_2",
                "message": "bad",
            },
            {
                "type": "page",
                "page": 2,
                "url": "https://www.avito.ru/moskva?p=2",
                "message": "HTTP 500",
            },
            {"type": "fatal", "message": "boom"},
        ],
    }


def test_json_valid_result_with_empty_stop_page() -> None:
    result = SearchResult(
        pages=(
            PageResult(
                page=1,
                url="https://www.avito.ru/moskva?q=iphone",
                status="ok",
                listings=(LISTING,),
            ),
            PageResult(
                page=2,
                url="https://www.avito.ru/moskva?q=iphone&p=2",
                status="empty",
                listings=(),
            ),
        ),
        requested_pages=100,
        stop_reason="empty",
    )

    payload = json.loads(render_result(result, "json"))

    assert payload["requested_pages"] == 100
    assert payload["stop_reason"] == "empty"
    assert payload["errors"] == []
    assert [page["status"] for page in payload["pages"]] == ["ok", "empty"]


def test_plain_renders_pages_listings_and_errors_line_by_line() -> None:
    listings = (
        Listing(
            item_id="1",
            title="Range",
            price_min=0,
            price_max=5000,
            price_unit=None,
            price_raw="до 5 000 ₽",
            url="https://www.avito.ru/moskva/item_1",
        ),
        Listing(
            item_id="2",
            title="Rent",
            price_min=1200,
            price_max=None,
            price_unit="month",
            price_raw="от 1 200 ₽/мес",
            url="https://www.avito.ru/moskva/item_2",
        ),
    )
    result = SearchResult(
        pages=(
            PageResult(
                page=1,
                url="https://www.avito.ru/moskva?q=iphone",
                status="ok",
                listings=listings,
            ),
            PageResult(
                page=2,
                url="https://www.avito.ru/moskva?q=iphone&p=2",
                status="empty",
                listings=(),
            ),
        ),
        errors=(
            PriceError(item_id="4", url="https://www.avito.ru/moskva/item_4", message="bad price"),
            PageError(page=3, url="https://www.avito.ru/moskva?p=3", message="HTTP 500"),
            FatalError("boom"),
        ),
        requested_pages=3,
        stop_reason="page_error",
    )

    text = render_result(result, "plain")

    assert text == (
        "page 1 https://www.avito.ru/moskva?q=iphone\n"
        "1\t0-5000\tRange\thttps://www.avito.ru/moskva/item_1\n"
        "2\tот 1200/month\tRent\thttps://www.avito.ru/moskva/item_2\n"
        "page 2 https://www.avito.ru/moskva?q=iphone&p=2\n"
        "error: item 4 https://www.avito.ru/moskva/item_4: bad price\n"
        "error: page 3 https://www.avito.ru/moskva?p=3: HTTP 500\n"
        "error: boom\n"
    )


def test_plain_empty_result_is_empty_string() -> None:
    assert render_result(SearchResult(), "plain") == ""


def test_render_rejects_unknown_mode() -> None:
    with pytest.raises(ValueError, match="unsupported output mode"):
        render_result(SearchResult(), "xml")


def test_write_output_replaces_atomically_and_preserves_mode(tmp_path: Path) -> None:
    target = tmp_path / "listings.json"
    write_output(target, "first")
    os.chmod(target, 0o640)

    write_output(target, "second")

    assert target.read_text(encoding="utf-8") == "second"
    assert stat.S_IMODE(target.stat().st_mode) == 0o640
    assert [path.name for path in tmp_path.iterdir()] == ["listings.json"]
