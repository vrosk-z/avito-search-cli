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
    PriceError,
    SearchResult,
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
)


def test_json_envelope_contains_listings_and_errors() -> None:
    result = SearchResult(
        (LISTING,),
        (
            PriceError(item_id="2", url="https://www.avito.ru/moskva/item_2", message="bad"),
            PageError(page=2, url="https://www.avito.ru/moskva?p=2", message="HTTP 500"),
            FatalError("boom"),
        ),
    )

    payload = json.loads(render_result(result, "json"))

    assert payload == {
        "listings": [
            {
                "item_id": "1",
                "title": "=2+2",
                "price_min": 1200,
                "price_max": 1200,
                "price_unit": "month",
                "price_raw": "1 200 ₽/мес",
                "url": "https://www.avito.ru/moskva/item_1",
            }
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


def test_plain_renders_listings_and_errors_line_by_line() -> None:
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
        Listing(
            item_id="3",
            title="Broken",
            price_min=None,
            price_max=None,
            price_unit=None,
            price_raw="непонятно",
            url="https://www.avito.ru/moskva/item_3",
        ),
    )
    errors = (
        PriceError(item_id="4", url="https://www.avito.ru/moskva/item_4", message="bad price"),
        PageError(page=2, url="https://www.avito.ru/moskva?p=2", message="HTTP 500"),
        FatalError("boom"),
    )

    text = render_result(SearchResult(listings, errors), "plain")

    assert text == (
        "1\t0-5000\tRange\thttps://www.avito.ru/moskva/item_1\n"
        "2\tот 1200/month\tRent\thttps://www.avito.ru/moskva/item_2\n"
        "3\tнепонятно\tBroken\thttps://www.avito.ru/moskva/item_3\n"
        "error: item 4 https://www.avito.ru/moskva/item_4: bad price\n"
        "error: page 2 https://www.avito.ru/moskva?p=2: HTTP 500\n"
        "error: boom\n"
    )


def test_plain_empty_result_is_empty_string() -> None:
    assert render_result(SearchResult(()), "plain") == ""


def test_render_rejects_unknown_mode() -> None:
    with pytest.raises(ValueError, match="unsupported output mode"):
        render_result(SearchResult(()), "xml")


def test_write_output_replaces_atomically_and_preserves_mode(tmp_path: Path) -> None:
    target = tmp_path / "listings.json"
    write_output(target, "first")
    os.chmod(target, 0o640)

    write_output(target, "second")

    assert target.read_text(encoding="utf-8") == "second"
    assert stat.S_IMODE(target.stat().st_mode) == 0o640
    assert [path.name for path in tmp_path.iterdir()] == ["listings.json"]
