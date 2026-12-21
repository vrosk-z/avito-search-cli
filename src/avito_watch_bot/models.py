"""Domain models."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Listing:
    item_id: str
    title: str
    price: int | None
    url: str
