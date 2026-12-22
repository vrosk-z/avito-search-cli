"""Render search results as plain lines or a JSON document."""

from __future__ import annotations

import json
import os
import re
import stat
import tempfile
from pathlib import Path

from .models import (
    FatalError,
    Listing,
    PageError,
    PageResult,
    PriceError,
    ScrapeError,
    SearchResult,
    Seller,
)

_WHITESPACE_RE = re.compile(r"\s+")


def render_result(result: SearchResult, output_mode: str) -> str:
    if output_mode == "json":
        return _render_json(result)
    if output_mode == "plain":
        return _render_plain(result)
    raise ValueError(f"unsupported output mode: {output_mode!r}")


def _one_line(text: str) -> str:
    return _WHITESPACE_RE.sub(" ", text).strip()


def _seller_dict(seller: Seller) -> dict[str, object]:
    return {
        "name": seller.name,
        "url": seller.url,
        "rating": seller.rating,
        "reviews": seller.reviews,
        "badges": list(seller.badges),
    }


def _listing_dict(listing: Listing) -> dict[str, object]:
    return {
        "item_id": listing.item_id,
        "title": listing.title,
        "price_min": listing.price_min,
        "price_max": listing.price_max,
        "price_unit": listing.price_unit,
        "price_raw": listing.price_raw,
        "url": listing.url,
        "location": listing.location,
        "params": listing.params,
        "description_preview": listing.description_preview,
        "photos": list(listing.photos),
        "seller": _seller_dict(listing.seller) if listing.seller is not None else None,
        "date_text": listing.date_text,
        "old_price": listing.old_price,
        "old_price_raw": listing.old_price_raw,
        "discount": listing.discount,
    }


def _page_dict(page: PageResult) -> dict[str, object]:
    return {
        "page": page.page,
        "url": page.url,
        "status": page.status,
        "listings": [_listing_dict(listing) for listing in page.listings],
    }


def _error_dict(error: ScrapeError) -> dict[str, object]:
    if isinstance(error, PriceError):
        return {
            "type": "price",
            "item_id": error.item_id,
            "url": error.url,
            "message": error.message,
        }
    if isinstance(error, PageError):
        return {
            "type": "page",
            "page": error.page,
            "url": error.url,
            "message": error.message,
        }
    if isinstance(error, FatalError):
        return {"type": "fatal", "message": error.message}
    raise TypeError(f"unsupported error type: {type(error).__name__}")


def _render_json(result: SearchResult) -> str:
    payload = {
        "requested_pages": result.requested_pages,
        "stop_reason": result.stop_reason,
        "pages": [_page_dict(page) for page in result.pages],
        "errors": [_error_dict(error) for error in result.errors],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def _format_price(listing: Listing) -> str:
    if listing.price_min is None and listing.price_max is None:
        cell = listing.price_raw
    elif listing.price_min == listing.price_max:
        cell = str(listing.price_min)
    elif listing.price_max is None:
        cell = f"от {listing.price_min}"
    else:
        cell = f"{listing.price_min}-{listing.price_max}"
    if listing.price_unit is not None and cell:
        cell = f"{cell}/{listing.price_unit}"
    return _one_line(cell)


def _plain_listing_line(listing: Listing) -> str:
    return "\t".join(
        (
            _one_line(listing.item_id),
            _format_price(listing),
            _one_line(listing.title),
            _one_line(listing.url),
        )
    )


def _plain_error_line(error: ScrapeError) -> str:
    if isinstance(error, PriceError):
        return f"error: item {error.item_id} {error.url}: {_one_line(error.message)}"
    if isinstance(error, PageError):
        return f"error: page {error.page} {error.url}: {_one_line(error.message)}"
    if isinstance(error, FatalError):
        return f"error: {_one_line(error.message)}"
    raise TypeError(f"unsupported error type: {type(error).__name__}")


def _render_plain(result: SearchResult) -> str:
    lines: list[str] = []
    for page in result.pages:
        lines.append(f"page {page.page} {_one_line(page.url)}")
        lines.extend(_plain_listing_line(listing) for listing in page.listings)
    lines.extend(_plain_error_line(error) for error in result.errors)
    if not lines:
        return ""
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
