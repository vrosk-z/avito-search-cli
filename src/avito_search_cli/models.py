"""Domain models."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ParsedPrice:
    price_min: int | None
    price_max: int | None
    unit: str | None = None


@dataclass(frozen=True, slots=True)
class Listing:
    item_id: str
    title: str
    price_min: int | None
    price_max: int | None
    price_unit: str | None
    price_raw: str
    url: str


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
    listings: tuple[Listing, ...]
    errors: tuple[ScrapeError, ...] = ()
