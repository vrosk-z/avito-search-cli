"""Extraction and URL rules for Avito search pages."""

from __future__ import annotations

import re
from urllib.parse import urljoin, urlsplit, urlunsplit

from .errors import InvalidUrlError
from .models import Listing

BASE_URL = "https://www.avito.ru"
ITEM_SELECTOR = '[data-marker="item"]'

EXTRACT_ITEMS_JS = """
els => els.map(el => {
    const link = el.querySelector('a[data-marker="item-title"]');
    const meta = el.querySelector('meta[itemprop="price"]');
    const price = el.querySelector('[data-marker="item-price"]');
    return {
        item_id: el.getAttribute('data-item-id') || '',
        title: link ? link.textContent.trim() : '',
        href: link ? link.getAttribute('href') : '',
        price: meta ? meta.getAttribute('content') : (price ? price.textContent : ''),
    };
})
"""

_ITEM_ID_RE = re.compile(r"_(\d+)(?:[/?#]|$)")
_DIGITS_RE = re.compile(r"^\d+$")
_PRICE_RE = re.compile(r"^(?:от)?(\d+)(?:₽|руб\.?)?$", re.IGNORECASE)
_WHITESPACE_RE = re.compile(r"[\s\u00a0\u202f]+")
_NOT_LISTED_PRICES = frozenset({"цена не указана", "нет цены"})

BLOCK_MARKERS = (
    "доступ ограничен",
    "подтвердите, что вы не робот",
    "проверка на робота",
    "вы не робот",
    "проблема с ip",
    "слишком много запросов",
    "captcha",
)

EMPTY_MARKERS = (
    "ничего не найдено",
    "объявления не найдены",
    "нет объявлений",
)

CHALLENGE_MARKERS = (
    "проверка безопасности",
    "нужна небольшая проверка браузера",
    "проверка браузера",
)


def parse_price(value: str | None) -> int | None:
    """Return whole rubles from Avito price text or meta content."""
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    if text.lower() in _NOT_LISTED_PRICES:
        return None
    compact = _WHITESPACE_RE.sub("", text)
    match = _PRICE_RE.fullmatch(compact)
    if match is None:
        raise ValueError(f"unrecognized price format: {value!r}")
    return int(match.group(1))


def extract_item_id(href: str) -> str | None:
    """Return the numeric listing id from an Avito item URL."""
    matches = _ITEM_ID_RE.findall(href)
    return matches[-1] if matches else None


def listings_from_raw(raw: list[dict[str, str]]) -> list[Listing]:
    listings: list[Listing] = []
    seen: set[str] = set()
    for card in raw:
        title = (card.get("title") or "").strip()
        href = (card.get("href") or "").strip()
        card_id = (card.get("item_id") or "").strip()
        item_id = card_id if _DIGITS_RE.fullmatch(card_id) else extract_item_id(href)
        if not title or not href or item_id is None or item_id in seen:
            continue
        seen.add(item_id)
        try:
            price = parse_price(card.get("price"))
        except ValueError as exc:
            raise ValueError(f"{exc} (item {item_id})") from exc
        listings.append(
            Listing(
                item_id=item_id,
                title=title,
                price=price,
                url=urljoin(BASE_URL, href),
            )
        )
    return listings


def validate_search_url(url: str) -> str:
    parsed = urlsplit(url.strip())
    if parsed.scheme.lower() not in {"http", "https"}:
        raise InvalidUrlError("URL must use http or https")
    host = (parsed.hostname or "").lower()
    if host != "avito.ru" and not host.endswith(".avito.ru"):
        raise InvalidUrlError("URL must point to avito.ru")
    if parsed.username is not None or parsed.password is not None:
        raise InvalidUrlError("URL must not contain credentials")
    if parsed.port not in (None, 80, 443):
        raise InvalidUrlError("URL must not use a non-standard port")
    return urlunsplit(("https", host, parsed.path or "/", parsed.query, ""))


def page_url(base_url: str, page: int) -> str:
    if page < 1:
        raise ValueError("page must be at least 1")
    parsed = urlsplit(base_url)
    parts = [part for part in parsed.query.split("&") if part]
    start = 1
    kept: list[str] = []
    for part in parts:
        key, _, value = part.partition("=")
        if key == "p":
            if value.isdigit() and int(value) > 0:
                start = int(value)
            continue
        kept.append(part)
    target = start + page - 1
    if target > 1:
        kept.append(f"p={target}")
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path or "/", "&".join(kept), ""))


def is_blocked_page(title: str, body: str) -> bool:
    haystack = f"{title}\n{body}".lower()
    return any(marker in haystack for marker in BLOCK_MARKERS)


def is_challenge_page(title: str, body: str) -> bool:
    haystack = f"{title}\n{body}".lower()
    return any(marker in haystack for marker in CHALLENGE_MARKERS)


def is_empty_search_page(title: str, body: str) -> bool:
    haystack = f"{title}\n{body}".lower()
    return any(marker in haystack for marker in EMPTY_MARKERS)
