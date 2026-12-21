"""Render parsed listings as JSON, CSV or a text table."""

from __future__ import annotations

import csv
import io
import json
import os
import tempfile
from collections.abc import Sequence
from pathlib import Path

from .models import Listing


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
        "url": listing.url,
    }


def _render_json(listings: Sequence[Listing]) -> str:
    payload = [_listing_dict(listing) for listing in listings]
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def _render_csv(listings: Sequence[Listing]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["item_id", "title", "price", "url"])
    for listing in listings:
        writer.writerow(
            [
                listing.item_id,
                listing.title,
                "" if listing.price is None else listing.price,
                listing.url,
            ]
        )
    return buffer.getvalue()


def _render_table(listings: Sequence[Listing]) -> str:
    if not listings:
        return "No listings found.\n"
    rows = [("ID", "PRICE", "TITLE", "URL")]
    rows.extend(
        (
            listing.item_id,
            "" if listing.price is None else str(listing.price),
            listing.title,
            listing.url,
        )
        for listing in listings
    )
    widths = [max(len(row[column]) for row in rows) for column in range(4)]
    lines = []
    for index, row in enumerate(rows):
        lines.append(
            f"{row[0]:<{widths[0]}}  {row[1]:>{widths[1]}}  {row[2]:<{widths[2]}}  {row[3]}"
        )
        if index == 0:
            lines.append("  ".join("-" * width for width in widths))
    return "\n".join(lines) + "\n"


def write_output(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    temp_path = Path(temp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        temp_path.replace(path)
    except BaseException:
        temp_path.unlink(missing_ok=True)
        raise
