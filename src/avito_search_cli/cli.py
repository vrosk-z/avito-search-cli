"""Command-line interface for the Avito parser."""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import NoReturn, TypedDict, Unpack

from pydantic import ValidationError

from .config import ProxyConfig, Settings
from .errors import AvitoError
from .models import FatalError, SearchResult
from .output import render_result, write_output
from .scraper import parse_search


class _ArgumentParser(argparse.ArgumentParser):
    _raw_args: tuple[str, ...] = ()

    def error(self, message: str) -> NoReturn:
        if "--json" in self._raw_args:
            result = SearchResult((), (FatalError(f"invalid arguments: {message}"),))
            sys.stdout.write(render_result(result, "json"))
            raise SystemExit(2)
        super().error(message)


def build_parser() -> _ArgumentParser:
    parser = _ArgumentParser(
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
    parser.set_defaults(output_mode="plain")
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


def _write(text: str, output: Path | None) -> None:
    if output is not None:
        write_output(output, text)
    else:
        sys.stdout.write(text)


def _report_config_error(message: str, args: argparse.Namespace) -> int:
    if args.output_mode == "json":
        result = SearchResult((), (FatalError(message),))
        try:
            _write(render_result(result, "json"), args.output)
        except OSError as exc:
            sys.stderr.write(
                render_result(
                    SearchResult((), (FatalError(f"failed to write output: {exc}"),)),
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
    try:
        settings = _build_settings(args)
    except ValidationError as exc:
        return _report_config_error(f"invalid configuration: {_validation_message(exc)}", args)
    except ValueError as exc:
        return _report_config_error(f"invalid configuration: {exc}", args)
    try:
        result = asyncio.run(parse_search(args.url, settings))
    except AvitoError as exc:
        result = SearchResult((), (FatalError(_redact(str(exc), settings)),))
    text = render_result(result, args.output_mode)
    try:
        _write(text, args.output)
    except OSError as exc:
        message = f"failed to write output: {exc}"
        if args.output_mode == "json":
            sys.stderr.write(render_result(SearchResult((), (FatalError(message),)), "json"))
        else:
            print(f"error: {message}", file=sys.stderr)
        return 1
    if result.errors:
        return 1
    return 0
