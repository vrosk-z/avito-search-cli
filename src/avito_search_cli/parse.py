"""Extraction and URL rules for Avito search pages."""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal
from urllib.parse import urljoin, urlsplit, urlunsplit

from .errors import InvalidUrlError
from .models import Listing, ParsedPrice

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
_WHITESPACE_RE = re.compile(r"\s+")
_LABEL_RE = re.compile(r"^(?:цена|стоимость)\s*:?\s*")
_FROM_RE = re.compile(r"^от\s*(?=\d)")
_PUNCT_RE = re.compile(r"[.,:;!?()\[\]]+")
_HAGGLING_RE = re.compile(
    r"(?:\s*[,;/\-()]*\s*(?:возможен\s+)?(?:торг|обмен)(?:\s+уместен)?\s*[,;/\-()]*)+\s*$"
)
_CURRENCY_RE = re.compile(
    r"(?<![а-яa-z])(?:₽|руб(?:лей|ль|ля|\.)?|р\.?|rub\.?)(?![а-яa-z])",
    re.IGNORECASE,
)
_NUMBER_RE = re.compile(
    r"^(?P<number>(?:\d{1,3}(?: \d{3})+|\d+)(?:[.,]\d+)?)"
    r"(?:\s*(?P<multiplier>млн\.?|миллион(?:а|ов|ы)?|млрд\.?|миллиард(?:а|ов|ы)?"
    r"|тыс\.?|тысяч(?:а|и)?|[кk]))?$"
)
_NO_PRICE_HINTS = (
    "договор",
    "торг",
    "обмен",
    "не указан",
    "нет цены",
    "без цены",
    "уточняйте",
    "по запросу",
    "не указано",
)
_FREE_HINTS = ("бесплатно", "даром")
_UNIT_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\s*(?:/|в|за)\s*(?:год(?:а|у)?|лет)\s*$"), "year"),
    (re.compile(r"\s*(?:/|в|за)\s*(?:мес(?:яц(?:а|ев)?)?\.?)\s*$"), "month"),
    (re.compile(r"\s*(?:/|в|за)\s*(?:недел(?:ю|и|ь))\s*$"), "week"),
    (re.compile(r"\s*(?:/|в|за)\s*(?:сутки|суток|день|дня|дней)\s*$"), "day"),
    (re.compile(r"\s*(?:/|в|за)\s*(?:час(?:а|ов)?)\s*$"), "hour"),
    (re.compile(r"\s*(?:/|за)\s*(?:кг|килограмм(?:а|ов)?)\s*$"), "kg"),
    (re.compile(r"\s*(?:/|за)\s*(?:км|километр(?:а|ов)?)\s*$"), "km"),
    (re.compile(r"\s*(?:/|за)\s*(?:шт(?:ук[аиу]?|\.)?)\s*$"), "item"),
)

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


def _normalize(value: str) -> str:
    text = value.replace("\u00a0", " ").replace("\u202f", " ").replace("\u2009", " ")
    text = text.lower().replace("ё", "е")
    return _WHITESPACE_RE.sub(" ", text).strip()


def _multiplier_value(token: str) -> Decimal:
    key = token.rstrip(".").lower()
    if key.startswith(("млн", "миллион")):
        return Decimal(1_000_000)
    if key.startswith(("млрд", "миллиард")):
        return Decimal(1_000_000_000)
    if key.startswith("тыс") or key in {"к", "k"}:
        return Decimal(1_000)
    raise ValueError(f"unrecognized price multiplier: {token!r}")


def _extract_unit(text: str) -> tuple[str, str | None]:
    for pattern, unit in _UNIT_PATTERNS:
        updated = pattern.sub("", text)
        if updated != text:
            return updated.strip(), unit
    return text, None


def parse_price(value: str | None) -> ParsedPrice:
    """Normalize Russian Avito price text to rubles, origin flag and unit."""
    if value is None:
        return ParsedPrice(None)
    text = _normalize(value)
    if not text:
        return ParsedPrice(None)
    text = _LABEL_RE.sub("", text)
    compact = _WHITESPACE_RE.sub(" ", _PUNCT_RE.sub(" ", text)).strip()
    if any(hint in compact for hint in _FREE_HINTS):
        return ParsedPrice(0)
    if not any(character.isdigit() for character in compact):
        if any(hint in compact for hint in _NO_PRICE_HINTS):
            return ParsedPrice(None)
        raise ValueError(f"unrecognized price format: {value!r}")

    text = _HAGGLING_RE.sub("", text).strip()
    is_from = False
    match = _FROM_RE.match(text)
    if match is not None:
        is_from = True
        text = text[match.end() :].strip()

    text = _WHITESPACE_RE.sub(" ", _CURRENCY_RE.sub(" ", text)).strip()
    text, unit = _extract_unit(text)
    text = text.strip(" .;!")
    number_match = _NUMBER_RE.fullmatch(text)
    if number_match is None:
        raise ValueError(f"unrecognized price format: {value!r}")

    number = number_match.group("number").replace(" ", "").replace(",", ".")
    amount = Decimal(number)
    multiplier = number_match.group("multiplier")
    if multiplier is not None:
        amount *= _multiplier_value(multiplier)
    rounded = int(amount.to_integral_value(rounding=ROUND_HALF_UP))
    return ParsedPrice(amount=rounded, is_from=is_from, unit=unit)


def extract_item_id(href: str) -> str | None:
    """Return the numeric listing id from an Avito item URL path."""
    matches = _ITEM_ID_RE.findall(urlsplit(href).path)
    return matches[-1] if matches else None


def _listing_url(href: str) -> str | None:
    parsed = urlsplit(urljoin(BASE_URL, href))
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in {"http", "https"}:
        return None
    if host != "avito.ru" and not host.endswith(".avito.ru"):
        return None
    return urlunsplit(("https", host, parsed.path or "/", parsed.query, ""))


def listings_from_raw(raw: list[dict[str, str]]) -> list[Listing]:
    listings: list[Listing] = []
    seen: set[str] = set()
    for card in raw:
        title = (card.get("title") or "").strip()
        href = (card.get("href") or "").strip()
        card_id = (card.get("item_id") or "").strip()
        item_id = card_id if _DIGITS_RE.fullmatch(card_id) else extract_item_id(href)
        url = _listing_url(href) if href else None
        if not title or url is None or item_id is None or item_id in seen:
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
                price=price.amount,
                url=url,
                price_is_from=price.is_from,
                price_unit=price.unit,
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
