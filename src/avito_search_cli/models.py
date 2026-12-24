"""Domain models."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

type PageStatus = Literal["ok", "empty", "repeated", "error"]
type StopReason = Literal["completed", "empty", "repeated", "page_error", "fatal", "limit"]


@dataclass(frozen=True, slots=True)
class ParsedPrice:
    price_min: int | None
    price_max: int | None
    unit: str | None = None


@dataclass(frozen=True, slots=True)
class Seller:
    name: str | None
    url: str | None
    rating: float | None
    reviews: int | None
    badges: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Listing:
    item_id: str
    title: str
    price_min: int | None
    price_max: int | None
    price_unit: str | None
    price_raw: str
    url: str
    location: str | None = None
    params: str | None = None
    description_preview: str | None = None
    photos: tuple[str, ...] = ()
    seller: Seller | None = None
    date_text: str | None = None
    old_price: int | None = None
    old_price_raw: str | None = None
    discount: str | None = None


@dataclass(frozen=True, slots=True)
class PageResult:
    page: int
    url: str
    status: PageStatus
    listings: tuple[Listing, ...]


@dataclass(frozen=True, slots=True)
class PriceError:
    item_id: str
    url: str
    message: str


@dataclass(frozen=True, slots=True)
class PageError:
    page: int
    url: str
    message: str


@dataclass(frozen=True, slots=True)
class FatalError:
    message: str


type ScrapeError = PriceError | PageError | FatalError


@dataclass(frozen=True, slots=True)
class SearchResult:
    pages: tuple[PageResult, ...] = ()
    errors: tuple[ScrapeError, ...] = ()
    requested_pages: int = 1
    stop_reason: StopReason = "completed"

    @property
    def listings(self) -> tuple[Listing, ...]:
        return tuple(listing for page in self.pages for listing in page.listings)
