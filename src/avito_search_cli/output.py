"""Render parsed listings as JSON, CSV or a text table."""

from __future__ import annotations

import csv
import io
import json
import os
import stat
import tempfile
import unicodedata
from collections.abc import Sequence
from pathlib import Path

from .models import Listing

_CSV_COLUMNS = ("item_id", "title", "price", "price_is_from", "price_unit", "url")
_CSV_FORMULA_PREFIXES = frozenset("=+-@\t\r")


def render_listings(listings: Sequence[Listing], output_format: str) -> str:
    if output_format == "json":
        return _render_json(listings)
    if output_format == "csv":
        return _render_csv(listings)
    if output_format == "table":
        return _render_table(listings)
    raise ValueError(f"unsupported output format: {output_format!r}")


def _listing_dict(listing: Listing) -> dict[str, object]:
    return {
        "item_id": listing.item_id,
        "title": listing.title,
        "price": listing.price,
        "price_is_from": listing.price_is_from,
        "price_unit": listing.price_unit,
        "url": listing.url,
    }


def _render_json(listings: Sequence[Listing]) -> str:
    payload = [_listing_dict(listing) for listing in listings]
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def _csv_safe(value: str) -> str:
    return f"'{value}" if value and value[0] in _CSV_FORMULA_PREFIXES else value


def _render_csv(listings: Sequence[Listing]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(_CSV_COLUMNS)
    for listing in listings:
        writer.writerow(
            [
                _csv_safe(listing.item_id),
                _csv_safe(listing.title),
                "" if listing.price is None else listing.price,
                "true" if listing.price_is_from else "false",
                "" if listing.price_unit is None else listing.price_unit,
                _csv_safe(listing.url),
            ]
        )
    return buffer.getvalue()


def _display_width(text: str) -> int:
    width = 0
    for character in text:
        if unicodedata.combining(character):
            continue
        width += 2 if unicodedata.east_asian_width(character) in {"W", "F"} else 1
    return width


def _pad(text: str, width: int, *, right: bool = False) -> str:
    padding = " " * max(width - _display_width(text), 0)
    return f"{padding}{text}" if right else f"{text}{padding}"


def _price_cell(listing: Listing) -> str:
    if listing.price is None:
        return ""
    cell = str(listing.price)
    if listing.price_is_from:
        cell = f"from {cell}"
    if listing.price_unit is not None:
        cell = f"{cell}/{listing.price_unit}"
    return cell


def _render_table(listings: Sequence[Listing]) -> str:
    if not listings:
        return "No listings found.\n"
    rows = [("ID", "PRICE", "TITLE", "URL")]
    rows.extend(
        (
            listing.item_id,
            _price_cell(listing),
            listing.title,
            listing.url,
        )
        for listing in listings
    )
    widths = [max(_display_width(row[column]) for row in rows) for column in range(4)]
    lines = []
    for index, row in enumerate(rows):
        lines.append(
            f"{_pad(row[0], widths[0])}  {_pad(row[1], widths[1], right=True)}  "
            f"{_pad(row[2], widths[2])}  {row[3]}"
        )
        if index == 0:
            lines.append("  ".join("-" * width for width in widths))
    return "\n".join(lines) + "\n"


def _output_mode(path: Path) -> int:
    try:
        return stat.S_IMODE(path.stat().st_mode)
    except FileNotFoundError:
        umask = os.umask(0)
        os.umask(umask)
        return 0o666 & ~umask


def write_output(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = _output_mode(path)
    fd, temp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    temp_path = Path(temp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temp_path, mode)
        temp_path.replace(path)
    except BaseException:
        temp_path.unlink(missing_ok=True)
        raise
