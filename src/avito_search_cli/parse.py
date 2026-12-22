"""Extraction and URL rules for Avito search pages."""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal
from urllib.parse import urljoin, urlsplit, urlunsplit

from .errors import InvalidUrlError
from .models import Listing, ParsedPrice, PriceError

BASE_URL = "https://www.avito.ru"
ITEM_SELECTOR = '[data-marker="item"]'

EXTRACT_ITEMS_JS = """
els => els.map(el => {
    const link = el.querySelector('a[data-marker="item-title"]');
    const meta = el.querySelector('meta[itemprop="price"]');
    const price = el.querySelector('[data-marker="item-price"]');
    const priceText = price ? price.textContent.trim() : '';
    return {
        item_id: el.getAttribute('data-item-id') || '',
        title: link ? link.textContent.trim() : '',
        href: link ? link.getAttribute('href') : '',
        price: priceText || (meta ? meta.getAttribute('content') : ''),
    };
})
"""

_ITEM_ID_RE = re.compile(r"_(\d+)(?:[/?#]|$)")
_DIGITS_RE = re.compile(r"^\d+$")
_WHITESPACE_RE = re.compile(r"\s+")
_LABEL_RE = re.compile(r"^(?:цена|стоимость)\s*:?\s*")
_PUNCT_RE = re.compile(r"[.,:;!?()\[\]]+")
_HAGGLING_RE = re.compile(
    r"(?:\s*[,;/\-()]*\s*(?:возможен\s+)?(?:торг|обмен)(?:\s+уместен)?\s*[,;/\-()]*)+\s*$"
)
_CURRENCY_RE = re.compile(
    r"(?<![а-яa-z])(?:₽|руб(?:лей|ль|ля|\.)?|р\.?|rub\.?)(?![а-яa-z])",
    re.IGNORECASE,
)
_TRAILING_TOTAL_RE = re.compile(r"\s*(?:/|за)\s*(?:все|комплект)\s*$")
_NUMBER_PATTERN = r"(?:\d{1,3}(?: \d{3})+|\d+)(?:[.,]\d+)?"
_MULTIPLIER_PATTERN = (
    r"(?:млн\.?|миллион(?:а|ов|ы)?|млрд\.?|миллиард(?:а|ов|ы)?"
    r"|тыс\.?|тысяч(?:а|и)?|[кk])"
)
_AMOUNT_PATTERN = rf"{_NUMBER_PATTERN}(?:\s*{_MULTIPLIER_PATTERN})?"
_RANGE_RE = re.compile(
    rf"^(?:(?P<from>от)\s*)?(?P<low>{_AMOUNT_PATTERN})"
    rf"(?:\s*(?:до|[-–—])\s*(?P<high>{_AMOUNT_PATTERN}))?$"
)
_UP_TO_RE = re.compile(rf"^до\s*(?P<high>{_AMOUNT_PATTERN})$")
_AMOUNT_RE = re.compile(
    rf"^(?P<number>{_NUMBER_PATTERN})(?:\s*(?P<multiplier>{_MULTIPLIER_PATTERN}))?$"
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
    (
        re.compile(r"\s*(?:/|за)\s*(?:погонн(?:ый|ого|ых)\s+)?метр(?:а|ов)?\s*$"),
        "linear_meter",
    ),
    (
        re.compile(
            r"\s*(?:/|за)\s*(?:квадратн(?:ый|ого|ых)\s+метр(?:а|ов)?"
            r"|кв\.?\s*м\.?|м2|м²)\s*$"
        ),
        "square_meter",
    ),
    (
        re.compile(
            r"\s*(?:/|за)\s*(?:кубическ(?:ий|ого|их)\s+метр(?:а|ов)?"
            r"|куб\.?\s*м\.?|м3|м³)\s*$"
        ),
        "cubic_meter",
    ),
    (re.compile(r"\s*(?:/|за)\s*(?:кг|килограмм(?:а|ов)?)\s*$"), "kg"),
    (re.compile(r"\s*(?:/|за)\s*(?:км|километр(?:а|ов)?)\s*$"), "km"),
    (re.compile(r"\s*(?:/|за)\s*(?:шт(?:ук[аиу]?|\.)?)\s*$"), "item"),
)
PRICE_UNITS = frozenset(unit for _, unit in _UNIT_PATTERNS)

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


def _parse_amount(token: str) -> Decimal:
    match = _AMOUNT_RE.fullmatch(token.strip())
    if match is None:
        raise ValueError(f"unrecognized price amount: {token!r}")
    number = match.group("number").replace(" ", "").replace(",", ".")
    amount = Decimal(number)
    multiplier = match.group("multiplier")
    if multiplier is not None:
        amount *= _multiplier_value(multiplier)
    return amount


def _round_amount(amount: Decimal) -> int:
    return int(amount.to_integral_value(rounding=ROUND_HALF_UP))


def parse_price(value: str | None) -> ParsedPrice:
    """Normalize Russian Avito price text to ruble bounds, origin and unit."""
    if value is None:
        return ParsedPrice(None, None)
    text = _normalize(value)
    if not text:
        return ParsedPrice(None, None)
    text = _LABEL_RE.sub("", text)
    compact = _WHITESPACE_RE.sub(" ", _PUNCT_RE.sub(" ", text)).strip()
    if any(hint in compact for hint in _FREE_HINTS):
        return ParsedPrice(0, 0)
    if not any(character.isdigit() for character in compact):
        if any(hint in compact for hint in _NO_PRICE_HINTS):
            return ParsedPrice(None, None)
        raise ValueError(f"unrecognized price format: {value!r}")

    text = _HAGGLING_RE.sub("", text).strip()
    text = _WHITESPACE_RE.sub(" ", _CURRENCY_RE.sub(" ", text)).strip()
    text = _TRAILING_TOTAL_RE.sub("", text).strip()
    text, unit = _extract_unit(text)
    text = text.strip(" .;!")
    range_match = _RANGE_RE.fullmatch(text)
    if range_match is not None:
        low = _parse_amount(range_match.group("low"))
        high_token = range_match.group("high")
        if high_token is None:
            if range_match.group("from"):
                return ParsedPrice(_round_amount(low), None, unit=unit)
            amount = _round_amount(low)
            return ParsedPrice(amount, amount, unit=unit)
        high = _parse_amount(high_token)
        if low > high:
            raise ValueError(f"price range minimum exceeds maximum: {value!r}")
        return ParsedPrice(_round_amount(low), _round_amount(high), unit=unit)
    up_to_match = _UP_TO_RE.fullmatch(text)
    if up_to_match is not None:
        high = _parse_amount(up_to_match.group("high"))
        return ParsedPrice(0, _round_amount(high), unit=unit)
    raise ValueError(f"unrecognized price format: {value!r}")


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


def listings_from_raw(raw: list[dict[str, str]]) -> tuple[list[Listing], list[PriceError]]:
    listings: list[Listing] = []
    errors: list[PriceError] = []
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
        price_raw = (card.get("price") or "").strip()
        try:
            price = parse_price(price_raw)
        except ValueError as exc:
            errors.append(PriceError(item_id=item_id, url=url, message=str(exc)))
            price_min = None
            price_max = None
            price_unit = None
        else:
            price_min = price.price_min
            price_max = price.price_max
            price_unit = price.unit
        listings.append(
            Listing(
                item_id=item_id,
                title=title,
                price_min=price_min,
                price_max=price_max,
                price_unit=price_unit,
                price_raw=price_raw,
                url=url,
            )
        )
    return listings, errors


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
