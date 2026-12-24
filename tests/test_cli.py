from __future__ import annotations

import json
from pathlib import Path

import pytest

from avito_search_cli import cli
from avito_search_cli.config import Settings
from avito_search_cli.errors import InvalidUrlError
from avito_search_cli.models import (
    Listing,
    PageError,
    PageResult,
    PriceError,
    SearchResult,
    StopReason,
)

SEARCH_URL = "https://www.avito.ru/moskva?q=iphone"
LISTINGS = (
    Listing(
        item_id="1",
        title="iPhone 17",
        price_min=55000,
        price_max=55000,
        price_unit=None,
        price_raw="55 000 ₽",
        url="https://www.avito.ru/moskva/item_1",
    ),
    Listing(
        item_id="2",
        title="iPhone 14",
        price_min=None,
        price_max=None,
        price_unit=None,
        price_raw="Цена не указана",
        url="https://www.avito.ru/moskva/item_2",
    ),
)


def _listing_payload(listing: Listing) -> dict[str, object]:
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
        "seller": (
            {
                "name": listing.seller.name,
                "url": listing.seller.url,
                "rating": listing.seller.rating,
                "reviews": listing.seller.reviews,
                "badges": list(listing.seller.badges),
            }
            if listing.seller is not None
            else None
        ),
        "date_text": listing.date_text,
        "old_price": listing.old_price,
        "old_price_raw": listing.old_price_raw,
        "discount": listing.discount,
    }


def make_result(
    listings: tuple[Listing, ...] = LISTINGS,
    errors: tuple[PriceError | PageError, ...] = (),
    *,
    pages: tuple[PageResult, ...] | None = None,
    requested_pages: int = 1,
    stop_reason: StopReason = "completed",
) -> SearchResult:
    if pages is None:
        pages = (
            (PageResult(page=1, url=SEARCH_URL, status="ok", listings=tuple(listings)),)
            if listings
            else ()
        )
    return SearchResult(
        pages=pages,
        errors=errors,
        requested_pages=requested_pages,
        stop_reason=stop_reason,
    )


def test_cli_plain_output(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def fake_parse_search(url: str, settings: object) -> SearchResult:
        assert url == SEARCH_URL
        return make_result()

    monkeypatch.setattr(cli, "parse_search", fake_parse_search)

    code = cli.main([SEARCH_URL])

    assert code == 0
    captured = capsys.readouterr()
    assert captured.out == (
        f"page 1 {SEARCH_URL}\n"
        "1\t55000\tiPhone 17\thttps://www.avito.ru/moskva/item_1\n"
        "2\tЦена не указана\tiPhone 14\thttps://www.avito.ru/moskva/item_2\n"
    )
    assert captured.err == ""


def test_cli_plain_flag_is_accepted(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def fake_parse_search(url: str, settings: object) -> SearchResult:
        return make_result()

    monkeypatch.setattr(cli, "parse_search", fake_parse_search)

    code = cli.main([SEARCH_URL, "--plain"])

    assert code == 0
    assert "iPhone 17" in capsys.readouterr().out


def test_cli_json_output(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def fake_parse_search(url: str, settings: object) -> SearchResult:
        return make_result()

    monkeypatch.setattr(cli, "parse_search", fake_parse_search)

    code = cli.main([SEARCH_URL, "--json"])

    assert code == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out) == {
        "requested_pages": 1,
        "stop_reason": "completed",
        "pages": [
            {
                "page": 1,
                "url": SEARCH_URL,
                "status": "ok",
                "listings": [_listing_payload(listing) for listing in LISTINGS],
            }
        ],
        "errors": [],
    }
    assert captured.err == ""


def test_cli_json_partial_result_with_errors_exits_one(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    errors = (
        PriceError(
            item_id="1",
            url="https://www.avito.ru/moskva/item_1",
            message="unrecognized price format: 'x'",
        ),
        PageError(page=2, url="https://www.avito.ru/moskva?p=2", message="HTTP 500"),
    )

    async def fake_parse_search(url: str, settings: object) -> SearchResult:
        return make_result((LISTINGS[0],), errors)

    monkeypatch.setattr(cli, "parse_search", fake_parse_search)

    code = cli.main([SEARCH_URL, "--json"])

    assert code == 1
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert [listing["item_id"] for listing in payload["pages"][0]["listings"]] == ["1"]
    assert payload["errors"] == [
        {
            "type": "price",
            "item_id": "1",
            "url": "https://www.avito.ru/moskva/item_1",
            "message": "unrecognized price format: 'x'",
        },
        {
            "type": "page",
            "page": 2,
            "url": "https://www.avito.ru/moskva?p=2",
            "message": "HTTP 500",
        },
    ]
    assert captured.err == ""


def test_cli_plain_partial_result_with_errors_exits_one(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    error = PageError(page=2, url="https://www.avito.ru/moskva?p=2", message="HTTP 500")
    pages = (
        PageResult(
            page=1,
            url=SEARCH_URL,
            status="ok",
            listings=(LISTINGS[0],),
        ),
        PageResult(
            page=2,
            url="https://www.avito.ru/moskva?q=iphone&p=2",
            status="error",
            listings=(),
        ),
    )

    async def fake_parse_search(url: str, settings: object) -> SearchResult:
        return make_result(
            pages=pages,
            errors=(error,),
            requested_pages=2,
            stop_reason="page_error",
        )

    monkeypatch.setattr(cli, "parse_search", fake_parse_search)

    code = cli.main([SEARCH_URL, "--pages", "2"])

    assert code == 1
    captured = capsys.readouterr()
    assert captured.out == (
        f"page 1 {SEARCH_URL}\n"
        "1\t55000\tiPhone 17\thttps://www.avito.ru/moskva/item_1\n"
        "page 2 https://www.avito.ru/moskva?q=iphone&p=2\n"
        "error: page 2 https://www.avito.ru/moskva?p=2: HTTP 500\n"
    )
    assert captured.err == ""


def test_cli_json_output_file_contains_partial_and_errors(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    error = PageError(page=2, url="https://www.avito.ru/moskva?p=2", message="HTTP 500")
    pages = (
        PageResult(page=1, url=SEARCH_URL, status="ok", listings=(LISTINGS[0],)),
        PageResult(page=2, url=SEARCH_URL, status="error", listings=()),
    )

    async def fake_parse_search(url: str, settings: object) -> SearchResult:
        return make_result(
            pages=pages,
            errors=(error,),
            requested_pages=2,
            stop_reason="page_error",
        )

    monkeypatch.setattr(cli, "parse_search", fake_parse_search)
    output = tmp_path / "out" / "listings.json"

    code = cli.main([SEARCH_URL, "--json", "--output", str(output)])

    assert code == 1
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert [listing["item_id"] for listing in payload["pages"][0]["listings"]] == ["1"]
    assert payload["requested_pages"] == 2
    assert payload["stop_reason"] == "page_error"
    assert payload["errors"] == [
        {
            "type": "page",
            "page": 2,
            "url": "https://www.avito.ru/moskva?p=2",
            "message": "HTTP 500",
        }
    ]
    assert capsys.readouterr().out == ""


def test_cli_fatal_error_plain(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def fake_parse_search(url: str, settings: object) -> SearchResult:
        raise InvalidUrlError("bad url")

    monkeypatch.setattr(cli, "parse_search", fake_parse_search)

    code = cli.main(["https://example.com"])

    assert code == 1
    captured = capsys.readouterr()
    assert captured.out == "error: bad url\n"
    assert captured.err == ""


def test_cli_fatal_error_json(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def fake_parse_search(url: str, settings: object) -> SearchResult:
        raise InvalidUrlError("bad url")

    monkeypatch.setattr(cli, "parse_search", fake_parse_search)

    code = cli.main(["https://example.com", "--json"])

    assert code == 1
    captured = capsys.readouterr()
    assert json.loads(captured.out) == {
        "requested_pages": 1,
        "stop_reason": "fatal",
        "pages": [],
        "errors": [{"type": "fatal", "message": "bad url"}],
    }
    assert captured.err == ""


def test_cli_invalid_proxy_does_not_leak_password(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = cli.main([SEARCH_URL, "--proxy", "ftp://user:secret@proxy.example:21"])

    assert code == 2
    captured = capsys.readouterr()
    assert "secret" not in captured.err
    assert "proxy" in captured.err.lower()


def test_cli_json_config_error_is_json(capsys: pytest.CaptureFixture[str]) -> None:
    code = cli.main([SEARCH_URL, "--json", "--proxy", "ftp://user:secret@proxy.example:21"])

    assert code == 2
    captured = capsys.readouterr()
    assert captured.err == ""
    payload = json.loads(captured.out)
    assert payload["requested_pages"] == 1
    assert payload["stop_reason"] == "fatal"
    assert payload["pages"] == []
    assert payload["errors"][0]["type"] == "fatal"
    assert "proxy" in payload["errors"][0]["message"].lower()
    assert "secret" not in captured.out


def test_cli_empty_proxy_is_invalid(capsys: pytest.CaptureFixture[str]) -> None:
    code = cli.main([SEARCH_URL, "--proxy", "   "])

    assert code == 2
    captured = capsys.readouterr()
    assert "proxy URL is empty" in captured.err


def test_cli_json_argparse_error_is_json(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        cli.main([SEARCH_URL, "--json", "--pages", "abc"])

    assert exc_info.value.code == 2
    captured = capsys.readouterr()
    assert captured.err == ""
    payload = json.loads(captured.out)
    assert payload["requested_pages"] == 0
    assert payload["stop_reason"] == "fatal"
    assert payload["pages"] == []
    assert payload["errors"][0]["type"] == "fatal"
    assert "invalid arguments" in payload["errors"][0]["message"]


@pytest.mark.parametrize("value", ["inf", "-inf", "nan"])
def test_cli_rejects_non_finite_timeout(value: str, capsys: pytest.CaptureFixture[str]) -> None:
    code = cli.main([SEARCH_URL, f"--timeout={value}"])

    assert code == 2
    assert "invalid configuration" in capsys.readouterr().err


@pytest.mark.parametrize("value", ["0", "101"])
def test_cli_rejects_invalid_pages_from(value: str, capsys: pytest.CaptureFixture[str]) -> None:
    code = cli.main([SEARCH_URL, "--pages-from", value])

    assert code == 2
    assert "invalid configuration" in capsys.readouterr().err


@pytest.mark.parametrize("value", ["0", "-1"])
def test_cli_rejects_invalid_limit(value: str, capsys: pytest.CaptureFixture[str]) -> None:
    code = cli.main([SEARCH_URL, "--limit", value])

    assert code == 2
    assert "invalid configuration" in capsys.readouterr().err


@pytest.mark.parametrize("value", ["inf", "-inf", "nan"])
def test_cli_rejects_non_finite_backoff(value: str, capsys: pytest.CaptureFixture[str]) -> None:
    code = cli.main([SEARCH_URL, f"--backoff={value}"])

    assert code == 2
    assert "invalid configuration" in capsys.readouterr().err


def test_cli_redacts_proxy_credentials_from_errors(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def fake_parse_search(url: str, settings: object) -> SearchResult:
        raise InvalidUrlError("failed via socks5://proxyuser:s3cr3t@127.0.0.1:1080")

    monkeypatch.setattr(cli, "parse_search", fake_parse_search)

    code = cli.main([SEARCH_URL, "--proxy", "socks5://proxyuser:s3cr3t@127.0.0.1:1080"])

    assert code == 1
    captured = capsys.readouterr()
    assert "proxyuser" not in captured.out
    assert "s3cr3t" not in captured.out
    assert "***" in captured.out


def test_cli_reports_output_write_error(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    async def fake_parse_search(url: str, settings: object) -> SearchResult:
        return make_result()

    monkeypatch.setattr(cli, "parse_search", fake_parse_search)

    code = cli.main([SEARCH_URL, "--output", str(tmp_path)])

    assert code == 1
    captured = capsys.readouterr()
    assert "failed to write output" in captured.err


def test_cli_output_write_error_json_goes_to_stderr(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    async def fake_parse_search(url: str, settings: object) -> SearchResult:
        return make_result()

    monkeypatch.setattr(cli, "parse_search", fake_parse_search)

    code = cli.main([SEARCH_URL, "--json", "--output", str(tmp_path)])

    assert code == 1
    captured = capsys.readouterr()
    payload = json.loads(captured.err)
    assert payload["stop_reason"] == "fatal"
    assert payload["pages"] == []
    assert payload["errors"][0]["type"] == "fatal"
    assert "failed to write output" in payload["errors"][0]["message"]


def test_cli_passes_flags_to_settings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    seen: dict[str, object] = {}
    profile = tmp_path / "profile"

    async def fake_parse_search(url: str, settings: object) -> SearchResult:
        seen["settings"] = settings
        return SearchResult()

    monkeypatch.setattr(cli, "parse_search", fake_parse_search)

    code = cli.main(
        [
            SEARCH_URL,
            "--pages",
            "2",
            "--pages-from",
            "3",
            "--limit",
            "5",
            "--profile-dir",
            str(profile),
            "--headful",
            "--timeout",
            "30",
            "--delay",
            "0.5",
            "--challenge-timeout",
            "45",
            "--selector-timeout",
            "7",
            "--retries",
            "4",
            "--backoff",
            "0.25",
            "--backoff-factor",
            "3",
            "--max-backoff",
            "12",
            "--backoff-jitter",
            "0.1",
            "--proxy",
            "socks5://127.0.0.1:1080",
        ]
    )

    assert code == 0
    settings = seen["settings"]
    assert isinstance(settings, Settings)
    assert settings.pages == 2
    assert settings.pages_from == 3
    assert settings.limit == 5
    assert settings.profile_dir == profile
    assert settings.headless is False
    assert settings.timeout_s == 30
    assert settings.delay_s == 0.5
    assert settings.challenge_timeout_s == 45
    assert settings.selector_timeout_s == 7
    assert settings.retries == 4
    assert settings.retry_backoff_s == 0.25
    assert settings.retry_backoff_factor == 3
    assert settings.retry_max_backoff_s == 12
    assert settings.retry_jitter == 0.1
    assert settings.proxy is not None
    assert settings.proxy.server == "socks5://127.0.0.1:1080"


def test_cli_open_browser_mode_skips_parsing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: dict[str, object] = {}
    profile = tmp_path / "profile"

    async def fake_open_browser_session(url: str | None, settings: object) -> None:
        seen["url"] = url
        seen["settings"] = settings

    monkeypatch.setattr(cli, "open_browser_session", fake_open_browser_session)

    code = cli.main(["--open-browser", "--profile-dir", str(profile), "--headful"])

    assert code == 0
    assert seen["url"] is None
    settings = seen["settings"]
    assert isinstance(settings, Settings)
    assert settings.profile_dir == profile
    assert settings.headless is False
    assert capsys.readouterr().out == ""


def test_cli_open_browser_validates_url(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: dict[str, object] = {}

    async def fake_open_browser_session(url: str | None, settings: object) -> None:
        seen["url"] = url

    monkeypatch.setattr(cli, "open_browser_session", fake_open_browser_session)

    code = cli.main(["--open-browser", "https://www.avito.ru/"])

    assert code == 0
    assert seen["url"] == "https://www.avito.ru/"
    assert capsys.readouterr().out == ""


def test_cli_open_browser_rejects_non_avito_url(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def fake_open_browser_session(url: str | None, settings: object) -> None:
        raise AssertionError("browser must not open for an invalid URL")

    monkeypatch.setattr(cli, "open_browser_session", fake_open_browser_session)

    code = cli.main(["--open-browser", "https://example.com/"])

    assert code == 1
    captured = capsys.readouterr()
    assert "error: URL must point to avito.ru" in captured.out


def test_cli_requires_url_without_open_browser(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exc_info:
        cli.main([])

    assert exc_info.value.code == 2
    assert "url" in capsys.readouterr().err
