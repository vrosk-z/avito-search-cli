from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from avito_search_cli.models import Listing
from avito_search_cli.output import render_listings, write_output

LISTING = Listing(
    item_id="1",
    title="=2+2",
    price=1200,
    url="https://www.avito.ru/moskva/item_1",
    price_is_from=True,
    price_unit="month",
)


def test_csv_renders_price_flags_and_escapes_formulas() -> None:
    assert render_listings([LISTING], "csv") == (
        "item_id,title,price,price_is_from,price_unit,url\n"
        "1,'=2+2,1200,true,month,https://www.avito.ru/moskva/item_1\n"
    )


def test_table_renders_from_and_unit() -> None:
    text = render_listings([LISTING], "table")

    assert "from 1200/month" in text
    assert "PRICE" in text


def test_render_rejects_unknown_format() -> None:
    with pytest.raises(ValueError, match="unsupported output format"):
        render_listings([LISTING], "xml")


def test_write_output_replaces_atomically_and_preserves_mode(tmp_path: Path) -> None:
    target = tmp_path / "listings.json"
    write_output(target, "first")
    os.chmod(target, 0o640)

    write_output(target, "second")

    assert target.read_text(encoding="utf-8") == "second"
    assert stat.S_IMODE(target.stat().st_mode) == 0o640
    assert [path.name for path in tmp_path.iterdir()] == ["listings.json"]
