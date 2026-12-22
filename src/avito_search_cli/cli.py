"""Command-line interface for the Avito parser."""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TypedDict, Unpack

from pydantic import ValidationError

from .config import ProxyConfig, Settings
from .errors import AvitoError
from .output import render_listings, write_output
from .scraper import parse_search


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="avito-search-cli",
        description="Parse Avito search results with Camoufox headless.",
    )
    parser.add_argument("url", help="Avito search URL")
    parser.add_argument(
        "--pages", type=int, default=None, metavar="N", help="pages to fetch (default: 1)"
    )
    parser.add_argument(
        "--proxy",
        default=None,
        metavar="URL",
        help="proxy URL: http(s)://user:pass@host:port or socks5://user:pass@host:port",
    )
    parser.add_argument(
        "--format",
        choices=("json", "table", "csv"),
        default="json",
        help="output format (default: json)",
    )
    parser.add_argument(
        "--output", type=Path, default=None, metavar="FILE", help="write output to FILE"
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=None,
        metavar="SECONDS",
        help="navigation timeout (default: 60)",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=None,
        metavar="SECONDS",
        help="delay between pages (default: 1)",
    )
    parser.add_argument(
        "--challenge-timeout",
        type=float,
        default=None,
        metavar="SECONDS",
        help="time to wait for the browser check to finish (default: 60)",
    )
    return parser


def _validation_message(exc: ValidationError) -> str:
    parts = []
    for error in exc.errors():
        location = ".".join(str(part) for part in error["loc"]) or "settings"
        parts.append(f"{location}: {error['msg']}")
    return "; ".join(parts)


class _SettingsOverrides(TypedDict, total=False):
    proxy: ProxyConfig
    pages: int
    timeout_s: float
    delay_s: float
    challenge_timeout_s: float


def _settings_with_defaults(**overrides: Unpack[_SettingsOverrides]) -> Settings:
    return Settings(**overrides)


def _build_settings(args: argparse.Namespace) -> Settings:
    overrides: _SettingsOverrides = {}
    if args.proxy is not None:
        overrides["proxy"] = ProxyConfig.parse(args.proxy)
    if args.pages is not None:
        overrides["pages"] = args.pages
    if args.timeout is not None:
        overrides["timeout_s"] = args.timeout
    if args.delay is not None:
        overrides["delay_s"] = args.delay
    if args.challenge_timeout is not None:
        overrides["challenge_timeout_s"] = args.challenge_timeout
    return _settings_with_defaults(**overrides)


def _redact(message: str, settings: Settings) -> str:
    if settings.proxy is not None:
        return settings.proxy.redact(message)
    return message


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        settings = _build_settings(args)
    except ValidationError as exc:
        print(f"error: invalid configuration: {_validation_message(exc)}", file=sys.stderr)
        return 2
    except ValueError as exc:
        print(f"error: invalid configuration: {exc}", file=sys.stderr)
        return 2
    try:
        listings = asyncio.run(parse_search(args.url, settings))
    except AvitoError as exc:
        print(f"error: {_redact(str(exc), settings)}", file=sys.stderr)
        return 1
    text = render_listings(listings, args.format)
    try:
        if args.output is not None:
            write_output(args.output, text)
        else:
            sys.stdout.write(text)
    except OSError as exc:
        print(f"error: failed to write output: {exc}", file=sys.stderr)
        return 1
    return 0
