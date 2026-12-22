"""Domain models."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ParsedPrice:
    amount: int | None
    is_from: bool = False
    unit: str | None = None


@dataclass(frozen=True, slots=True)
class Listing:
    item_id: str
    title: str
    price: int | None
    url: str
    price_is_from: bool = False
    price_unit: str | None = None
