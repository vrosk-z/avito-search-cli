"""Command-line interface for the Avito parser."""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import NoReturn, TypedDict, Unpack

from pydantic import ValidationError

from .browser import open_browser_session
from .config import ProxyConfig, Settings
from .errors import AvitoError
from .models import FatalError, SearchResult
from .output import render_result, write_output
from .parse import validate_search_url
from .scraper import parse_search


class _ArgumentParser(argparse.ArgumentParser):
    _raw_args: tuple[str, ...] = ()

    def error(self, message: str) -> NoReturn:
        if "--json" in self._raw_args:
            result = SearchResult(
                errors=(FatalError(f"invalid arguments: {message}"),),
                requested_pages=0,
                stop_reason="fatal",
            )
            sys.stdout.write(render_result(result, "json"))
            raise SystemExit(2)
        super().error(message)


def build_parser() -> _ArgumentParser:
    parser = _ArgumentParser(
        prog="avito-search-cli",
        description="Parse Avito search results with Camoufox headless.",
    )
    parser.add_argument(
        "url", nargs="?", default=None, help="Avito search URL; optional with --open-browser"
    )
    parser.add_argument(
        "--pages", type=int, default=None, metavar="N", help="pages to fetch (default: 1)"
    )
    parser.add_argument(
        "--pages-from",
        type=int,
        default=None,
        metavar="N",
        help="first page number; overrides p in URL (default: URL p or 1)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        metavar="N",
        help="maximum listings to return (default: no limit)",
    )
    parser.add_argument(
        "--profile-dir",
        type=Path,
        default=None,
        metavar="DIR",
        help="persistent browser profile directory",
    )
    parser.add_argument(
        "--open-browser",
        action="store_true",
        help="open browser and wait until the window is closed; does not parse",
    )
    browser_mode = parser.add_mutually_exclusive_group()
    browser_mode.add_argument(
        "--headless",
        dest="headless",
        action="store_true",
        help="run browser without a window (default)",
    )
    browser_mode.add_argument(
        "--headful",
        dest="headless",
        action="store_false",
        help="show the browser window",
    )
    parser.add_argument(
        "--proxy",
        default=None,
        metavar="URL",
        help="proxy URL: http(s)://user:pass@host:port or socks5://user:pass@host:port",
    )
    output_mode = parser.add_mutually_exclusive_group()
    output_mode.add_argument(
        "--plain",
        dest="output_mode",
        action="store_const",
        const="plain",
        help="line-oriented output including errors (default)",
    )
    output_mode.add_argument(
        "--json",
        dest="output_mode",
        action="store_const",
        const="json",
        help="JSON document with listings and errors",
    )
    parser.set_defaults(output_mode="plain", headless=None)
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
        help="delay between pages (default: 3)",
    )
    parser.add_argument(
        "--challenge-timeout",
        type=float,
        default=None,
        metavar="SECONDS",
        help="time to wait for the browser check to finish (default: 60)",
    )
    parser.add_argument(
        "--selector-timeout",
        type=float,
        default=None,
        metavar="SECONDS",
        help="wait for listing cards (default: 15)",
    )
    parser.add_argument(
        "--retries",
        type=int,
        default=None,
        metavar="N",
        help="retry attempts per page after transient failures (default: 2)",
    )
    parser.add_argument(
        "--backoff",
        type=float,
        default=None,
        metavar="SECONDS",
        help="base retry backoff delay (default: 1)",
    )
    parser.add_argument(
        "--backoff-factor",
        type=float,
        default=None,
        metavar="FACTOR",
        help="retry backoff multiplier (default: 2)",
    )
    parser.add_argument(
        "--max-backoff",
        type=float,
        default=None,
        metavar="SECONDS",
        help="maximum retry backoff delay (default: 30)",
    )
    parser.add_argument(
        "--backoff-jitter",
        type=float,
        default=None,
        metavar="FRACTION",
        help="random jitter fraction added to retry backoff, 0..1 (default: 0.25)",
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
    profile_dir: Path
    headless: bool
    pages: int
    pages_from: int
    limit: int
    timeout_s: float
    delay_s: float
    challenge_timeout_s: float
    selector_timeout_s: float
    retries: int
    retry_backoff_s: float
    retry_backoff_factor: float
    retry_max_backoff_s: float
    retry_jitter: float


def _settings_with_defaults(**overrides: Unpack[_SettingsOverrides]) -> Settings:
    return Settings(**overrides)


def _build_settings(args: argparse.Namespace) -> Settings:
    overrides: _SettingsOverrides = {}
    if args.proxy is not None:
        overrides["proxy"] = ProxyConfig.parse(args.proxy)
    if args.profile_dir is not None:
        overrides["profile_dir"] = args.profile_dir
    if args.headless is not None:
        overrides["headless"] = args.headless
    if args.pages is not None:
        overrides["pages"] = args.pages
    if args.pages_from is not None:
        overrides["pages_from"] = args.pages_from
    if args.limit is not None:
        overrides["limit"] = args.limit
    if args.timeout is not None:
        overrides["timeout_s"] = args.timeout
    if args.delay is not None:
        overrides["delay_s"] = args.delay
    if args.challenge_timeout is not None:
        overrides["challenge_timeout_s"] = args.challenge_timeout
    if args.selector_timeout is not None:
        overrides["selector_timeout_s"] = args.selector_timeout
    if args.retries is not None:
        overrides["retries"] = args.retries
    if args.backoff is not None:
        overrides["retry_backoff_s"] = args.backoff
    if args.backoff_factor is not None:
        overrides["retry_backoff_factor"] = args.backoff_factor
    if args.max_backoff is not None:
        overrides["retry_max_backoff_s"] = args.max_backoff
    if args.backoff_jitter is not None:
        overrides["retry_jitter"] = args.backoff_jitter
    return _settings_with_defaults(**overrides)


def _redact(message: str, settings: Settings) -> str:
    if settings.proxy is not None:
        return settings.proxy.redact(message)
    return message


def _write(text: str, output: Path | None) -> None:
    if output is not None:
        write_output(output, text)
    else:
        sys.stdout.write(text)


def _requested_pages(args: argparse.Namespace) -> int:
    pages = args.pages
    return pages if isinstance(pages, int) and pages > 0 else 1


def _report_config_error(message: str, args: argparse.Namespace) -> int:
    if args.output_mode == "json":
        requested_pages = _requested_pages(args)
        result = SearchResult(
            errors=(FatalError(message),),
            requested_pages=requested_pages,
            stop_reason="fatal",
        )
        try:
            _write(render_result(result, "json"), args.output)
        except OSError as exc:
            sys.stderr.write(
                render_result(
                    SearchResult(
                        errors=(FatalError(f"failed to write output: {exc}"),),
                        requested_pages=requested_pages,
                        stop_reason="fatal",
                    ),
                    "json",
                )
            )
    else:
        print(f"error: {message}", file=sys.stderr)
    return 2


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    parser._raw_args = tuple(argv) if argv is not None else tuple(sys.argv[1:])
    args = parser.parse_args(argv)
    if args.url is None and not args.open_browser:
        parser.error("the following arguments are required: url")
    try:
        settings = _build_settings(args)
    except ValidationError as exc:
        return _report_config_error(f"invalid configuration: {_validation_message(exc)}", args)
    except ValueError as exc:
        return _report_config_error(f"invalid configuration: {exc}", args)
    try:
        if args.open_browser:
            browser_url = validate_search_url(args.url) if args.url is not None else None
            asyncio.run(open_browser_session(browser_url, settings))
            return 0
        result = asyncio.run(parse_search(args.url, settings))
    except AvitoError as exc:
        result = SearchResult(
            errors=(FatalError(_redact(str(exc), settings)),),
            requested_pages=settings.pages,
            stop_reason="fatal",
        )
    text = render_result(result, args.output_mode)
    try:
        _write(text, args.output)
    except OSError as exc:
        message = f"failed to write output: {exc}"
        if args.output_mode == "json":
            sys.stderr.write(
                render_result(
                    SearchResult(
                        errors=(FatalError(message),),
                        requested_pages=result.requested_pages,
                        stop_reason="fatal",
                    ),
                    "json",
                )
            )
        else:
            print(f"error: {message}", file=sys.stderr)
        return 1
    if result.errors:
        return 1
    return 0
