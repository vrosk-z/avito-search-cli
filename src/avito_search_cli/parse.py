"""Extraction and URL rules for Avito search pages."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from decimal import ROUND_HALF_UP, Decimal
from urllib.parse import urljoin, urlsplit, urlunsplit

from .errors import InvalidUrlError
from .models import Listing, ParsedPrice, PriceError, Seller

BASE_URL = "https://www.avito.ru"
ITEM_SELECTOR = '[data-marker="item"]'

EXTRACT_ITEMS_JS = """
els => els.map(el => {
    const text = selector => {
        const node = el.querySelector(selector);
        return node ? (node.innerText || node.textContent || '').trim() : '';
    };
    const link = el.querySelector('a[data-marker="item-title"]');
    const meta = el.querySelector('meta[itemprop="price"]');
    const price = el.querySelector('[data-marker="item-price"]');
    const priceText = price ? (price.innerText || price.textContent || '').trim() : '';
    const sellerLink = el.querySelector('a[href*="src=search_seller_info"]');
    const sellerLines = sellerLink
        ? (sellerLink.innerText || '').split('\\n').map(line => line.trim()).filter(Boolean)
        : [];
    const photos = [
        ...el.querySelectorAll('[data-marker^="slider-image/image-"]'),
    ].map(node => (node.getAttribute('data-marker') || '').slice('slider-image/image-'.length));
    for (const img of el.querySelectorAll('img[itemprop="image"]')) {
        const src = img.getAttribute('src') || '';
        if (src) photos.push(src);
    }
    const descCandidates = [...el.querySelectorAll('p')].filter(node => {
        const style = node.getAttribute('style') || '';
        const match = style.match(/--module-max-lines-size:\\s*(\\d+)/);
        return match && Number(match[1]) >= 2;
    });
    descCandidates.sort((left, right) =>
        (right.innerText || right.textContent || '').length
        - (left.innerText || left.textContent || '').length
    );
    const description = descCandidates.length
        ? (descCandidates[0].innerText || descCandidates[0].textContent || '').trim()
        : '';
    return {
        item_id: el.getAttribute('data-item-id') || '',
        title: link ? (link.innerText || link.textContent || '').trim() : '',
        href: link ? link.getAttribute('href') || '' : '',
        price: priceText || (meta ? meta.getAttribute('content') || '' : ''),
        location: text('[data-marker="item-location"]'),
        params: text('[data-marker="item-specific-params"]'),
        description_preview: description,
        photos: photos,
        seller_name: text('[data-marker="seller-info/name"]')
            || (sellerLines.length ? sellerLines[0] : ''),
        seller_url: sellerLink ? sellerLink.getAttribute('href') || '' : '',
        seller_rating: text('[data-marker="seller-info/score"]')
            || text('[data-marker="seller-rating/score"]'),
        seller_reviews: text('[data-marker="seller-info/summary"]'),
        seller_badges: [...el.querySelectorAll('[data-marker^="badge-title-"]')]
            .map(node => (node.innerText || node.textContent || '').trim())
            .filter(Boolean),
        date_text: text('[data-marker="item-date"]'),
        old_price: text('[data-marker="old-price-value"]'),
        discount: text('[data-marker="discount-value"]'),
    };
})
"""

_ITEM_ID_RE = re.compile(r"_(\d+)(?:[/?#]|$)")
_DIGITS_RE = re.compile(r"^\d+$")
_RATING_RE = re.compile(r"^\d+(?:[.,]\d+)?$")
_REVIEWS_RE = re.compile(r"\d[\d\s\u00a0\u202f]*")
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


def _absolute_avito_url(href: str, *, keep_query: bool) -> str | None:
    try:
        parsed = urlsplit(urljoin(BASE_URL, href))
        host = (parsed.hostname or "").lower()
        port = parsed.port
    except ValueError:
        return None
    if parsed.scheme not in {"http", "https"}:
        return None
    if host != "avito.ru" and not host.endswith(".avito.ru"):
        return None
    if parsed.username is not None or parsed.password is not None:
        return None
    if port not in (None, 80, 443):
        return None
    query = parsed.query if keep_query else ""
    return urlunsplit(("https", host, parsed.path or "/", query, ""))


def _listing_url(href: str) -> str | None:
    return _absolute_avito_url(href, keep_query=True)


def _seller_url(href: str) -> str | None:
    return _absolute_avito_url(href, keep_query=False)


def _image_url(value: str) -> str | None:
    try:
        parsed = urlsplit(value)
        host = (parsed.hostname or "").lower()
        port = parsed.port
    except ValueError:
        return None
    if parsed.scheme != "https":
        return None
    if parsed.username is not None or parsed.password is not None:
        return None
    if port not in (None, 443):
        return None
    if (
        host != "avito.ru"
        and not host.endswith(".avito.ru")
        and host != "avito.st"
        and not host.endswith(".avito.st")
    ):
        return None
    return value


def _raw_string(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def _optional_text(value: object) -> str | None:
    text = _raw_string(value)
    return text or None


def _parse_rating(value: object) -> float | None:
    text = _raw_string(value)
    if not text or _RATING_RE.fullmatch(text) is None:
        return None
    rating = float(text.replace(",", "."))
    return rating if 0 <= rating <= 5 else None


def _parse_reviews(value: object) -> int | None:
    text = _raw_string(value)
    match = _REVIEWS_RE.search(text)
    if match is None:
        return None
    digits = re.sub(r"\D", "", match.group(0))
    return int(digits) if digits else None


def _parse_badges(value: object) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    badges: list[str] = []
    seen: set[str] = set()
    for item in value:
        text = _raw_string(item)
        if text and text not in seen:
            seen.add(text)
            badges.append(text)
    return tuple(badges)


def _parse_photos(value: object) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    photos: list[str] = []
    seen: set[str] = set()
    for item in value:
        url = _image_url(_raw_string(item))
        if url is not None and url not in seen:
            seen.add(url)
            photos.append(url)
    return tuple(photos)


def listings_from_raw(
    raw: Sequence[Mapping[str, object]],
) -> tuple[list[Listing], list[PriceError]]:
    listings: list[Listing] = []
    errors: list[PriceError] = []
    seen: set[str] = set()
    for card in raw:
        title = _raw_string(card.get("title"))
        href = _raw_string(card.get("href"))
        card_id = _raw_string(card.get("item_id"))
        item_id = card_id if _DIGITS_RE.fullmatch(card_id) else extract_item_id(href)
        url = _listing_url(href) if href else None
        if not title or url is None or item_id is None or item_id in seen:
            continue
        seen.add(item_id)
        price_raw = _raw_string(card.get("price"))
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

        old_price_raw = _optional_text(card.get("old_price"))
        old_price: int | None = None
        if old_price_raw is not None:
            try:
                parsed_old_price = parse_price(old_price_raw)
            except ValueError as exc:
                errors.append(PriceError(item_id=item_id, url=url, message=f"old price: {exc}"))
            else:
                if (
                    parsed_old_price.price_min is not None
                    and parsed_old_price.price_min == parsed_old_price.price_max
                    and parsed_old_price.unit is None
                ):
                    old_price = parsed_old_price.price_min

        seller_name = _optional_text(card.get("seller_name"))
        seller_href = _raw_string(card.get("seller_url"))
        seller_url = _seller_url(seller_href) if seller_href else None
        seller_rating = _parse_rating(card.get("seller_rating"))
        seller_reviews = _parse_reviews(card.get("seller_reviews"))
        seller_badges = _parse_badges(card.get("seller_badges"))
        seller = (
            Seller(
                name=seller_name,
                url=seller_url,
                rating=seller_rating,
                reviews=seller_reviews,
                badges=seller_badges,
            )
            if (
                seller_name is not None
                or seller_url is not None
                or seller_rating is not None
                or seller_reviews is not None
                or seller_badges
            )
            else None
        )

        listings.append(
            Listing(
                item_id=item_id,
                title=title,
                price_min=price_min,
                price_max=price_max,
                price_unit=price_unit,
                price_raw=price_raw,
                url=url,
                location=_optional_text(card.get("location")),
                params=_optional_text(card.get("params")),
                description_preview=_optional_text(card.get("description_preview")),
                photos=_parse_photos(card.get("photos")),
                seller=seller,
                date_text=_optional_text(card.get("date_text")),
                old_price=old_price,
                old_price_raw=old_price_raw,
                discount=_optional_text(card.get("discount")),
            )
        )
    return listings, errors


def validate_search_url(url: str) -> str:
    try:
        parsed = urlsplit(url.strip())
        host = (parsed.hostname or "").lower()
        port = parsed.port
    except ValueError as exc:
        raise InvalidUrlError("URL is malformed") from exc
    if parsed.scheme.lower() not in {"http", "https"}:
        raise InvalidUrlError("URL must use http or https")
    if host != "avito.ru" and not host.endswith(".avito.ru"):
        raise InvalidUrlError("URL must point to avito.ru")
    if parsed.username is not None or parsed.password is not None:
        raise InvalidUrlError("URL must not contain credentials")
    if port not in (None, 80, 443):
        raise InvalidUrlError("URL must not use a non-standard port")
    return urlunsplit(("https", host, parsed.path or "/", parsed.query, ""))


def page_start(base_url: str, override: int | None = None) -> int:
    if override is not None:
        if override < 1:
            raise ValueError("start page must be at least 1")
        return override
    start = 1
    parsed = urlsplit(base_url)
    for part in parsed.query.split("&"):
        key, _, value = part.partition("=")
        if key == "p" and value.isdigit() and int(value) > 0:
            start = int(value)
    return start


def page_url(base_url: str, page: int, *, start_page: int | None = None) -> str:
    if page < 1:
        raise ValueError("page must be at least 1")
    parsed = urlsplit(base_url)
    kept: list[str] = []
    for part in parsed.query.split("&"):
        if not part:
            continue
        key, _, _ = part.partition("=")
        if key == "p":
            continue
        kept.append(part)
    target = page_start(base_url, start_page) + page - 1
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
