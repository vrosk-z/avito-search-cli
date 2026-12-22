from __future__ import annotations

import json
from pathlib import Path

import pytest

from avito_search_cli import cli
from avito_search_cli.config import Settings
from avito_search_cli.errors import InvalidUrlError
from avito_search_cli.models import Listing

SEARCH_URL = "https://www.avito.ru/moskva?q=iphone"
LISTINGS = [
    Listing(
        item_id="1",
        title="iPhone 17",
        price=55000,
        url="https://www.avito.ru/moskva/item_1",
    ),
    Listing(
        item_id="2",
        title="iPhone 14",
        price=None,
        url="https://www.avito.ru/moskva/item_2",
    ),
]


def test_cli_json_output(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def fake_parse_search(url: str, settings: object) -> list[Listing]:
        assert url == SEARCH_URL
        return LISTINGS

    monkeypatch.setattr(cli, "parse_search", fake_parse_search)

    code = cli.main([SEARCH_URL])

    assert code == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out) == [
        {
            "item_id": "1",
            "title": "iPhone 17",
            "price": 55000,
            "price_is_from": False,
            "price_unit": None,
            "url": "https://www.avito.ru/moskva/item_1",
        },
        {
            "item_id": "2",
            "title": "iPhone 14",
            "price": None,
            "price_is_from": False,
            "price_unit": None,
            "url": "https://www.avito.ru/moskva/item_2",
        },
    ]
    assert captured.err == ""


def test_cli_json_includes_price_flags(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    listing = Listing(
        item_id="3",
        title="Аренда",
        price=1_200_000,
        url="https://www.avito.ru/moskva/item_3",
        price_is_from=True,
        price_unit="month",
    )

    async def fake_parse_search(url: str, settings: object) -> list[Listing]:
        return [listing]

    monkeypatch.setattr(cli, "parse_search", fake_parse_search)

    code = cli.main([SEARCH_URL])

    assert code == 0
    assert json.loads(capsys.readouterr().out) == [
        {
            "item_id": "3",
            "title": "Аренда",
            "price": 1_200_000,
            "price_is_from": True,
            "price_unit": "month",
            "url": "https://www.avito.ru/moskva/item_3",
        }
    ]


def test_cli_csv_to_file(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    async def fake_parse_search(url: str, settings: object) -> list[Listing]:
        return LISTINGS

    monkeypatch.setattr(cli, "parse_search", fake_parse_search)
    output = tmp_path / "out" / "listings.csv"

    code = cli.main([SEARCH_URL, "--format", "csv", "--output", str(output)])

    assert code == 0
    assert output.read_text(encoding="utf-8") == (
        "item_id,title,price,price_is_from,price_unit,url\n"
        "1,iPhone 17,55000,false,,https://www.avito.ru/moskva/item_1\n"
        "2,iPhone 14,,false,,https://www.avito.ru/moskva/item_2\n"
    )
    assert capsys.readouterr().out == ""


def test_cli_table_output(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def fake_parse_search(url: str, settings: object) -> list[Listing]:
        return LISTINGS

    monkeypatch.setattr(cli, "parse_search", fake_parse_search)

    code = cli.main([SEARCH_URL, "--format", "table"])

    assert code == 0
    out = capsys.readouterr().out
    assert "ID" in out
    assert "iPhone 17" in out
    assert "55000" in out


def test_cli_invalid_proxy_does_not_leak_password(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = cli.main([SEARCH_URL, "--proxy", "ftp://user:secret@proxy.example:21"])

    assert code == 2
    captured = capsys.readouterr()
    assert "secret" not in captured.err
    assert "proxy" in captured.err.lower()


def test_cli_empty_proxy_is_invalid(capsys: pytest.CaptureFixture[str]) -> None:
    code = cli.main([SEARCH_URL, "--proxy", "   "])

    assert code == 2
    captured = capsys.readouterr()
    assert "proxy URL is empty" in captured.err


@pytest.mark.parametrize("value", ["inf", "-inf", "nan"])
def test_cli_rejects_non_finite_timeout(value: str, capsys: pytest.CaptureFixture[str]) -> None:
    code = cli.main([SEARCH_URL, f"--timeout={value}"])

    assert code == 2
    assert "invalid configuration" in capsys.readouterr().err


def test_cli_reports_avito_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def fake_parse_search(url: str, settings: object) -> list[Listing]:
        raise InvalidUrlError("bad url")

    monkeypatch.setattr(cli, "parse_search", fake_parse_search)

    code = cli.main(["https://example.com"])

    assert code == 1
    assert "bad url" in capsys.readouterr().err


def test_cli_redacts_proxy_credentials_from_errors(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def fake_parse_search(url: str, settings: object) -> list[Listing]:
        raise InvalidUrlError("failed via socks5://proxyuser:s3cr3t@127.0.0.1:1080")

    monkeypatch.setattr(cli, "parse_search", fake_parse_search)

    code = cli.main([SEARCH_URL, "--proxy", "socks5://proxyuser:s3cr3t@127.0.0.1:1080"])

    assert code == 1
    captured = capsys.readouterr()
    assert "proxyuser" not in captured.err
    assert "s3cr3t" not in captured.err
    assert "***" in captured.err


def test_cli_reports_output_write_error(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    async def fake_parse_search(url: str, settings: object) -> list[Listing]:
        return LISTINGS

    monkeypatch.setattr(cli, "parse_search", fake_parse_search)

    code = cli.main([SEARCH_URL, "--output", str(tmp_path)])

    assert code == 1
    captured = capsys.readouterr()
    assert "failed to write output" in captured.err


def test_cli_passes_flags_to_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    async def fake_parse_search(url: str, settings: object) -> list[Listing]:
        seen["settings"] = settings
        return []

    monkeypatch.setattr(cli, "parse_search", fake_parse_search)

    code = cli.main(
        [
            SEARCH_URL,
            "--pages",
            "2",
            "--timeout",
            "30",
            "--delay",
            "0.5",
            "--challenge-timeout",
            "45",
            "--proxy",
            "socks5://127.0.0.1:1080",
        ]
    )

    assert code == 0
    settings = seen["settings"]
    assert isinstance(settings, Settings)
    assert settings.pages == 2
    assert settings.timeout_s == 30
    assert settings.delay_s == 0.5
    assert settings.challenge_timeout_s == 45
    assert settings.proxy is not None
    assert settings.proxy.server == "socks5://127.0.0.1:1080"
