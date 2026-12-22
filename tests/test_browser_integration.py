from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from playwright.async_api import Browser, BrowserContext

from avito_search_cli import browser as browser_module
from avito_search_cli.browser import open_browser, open_browser_session
from avito_search_cli.config import Settings
from avito_search_cli.models import Seller
from avito_search_cli.scraper import scrape_pages

pytestmark = pytest.mark.integration

FIXTURE = Path(__file__).parent / "fixtures" / "search.html"


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        body = FIXTURE.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return None


def _serve() -> tuple[ThreadingHTTPServer, str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    return server, f"http://{host}:{port}/search"


async def test_camoufox_headless_extracts_local_page() -> None:
    server, url = _serve()
    try:
        settings = Settings(pages=1, delay_s=0, timeout_s=30, selector_timeout_s=5)
        async with open_browser(settings) as browser:
            page = await browser.new_page()
            try:
                result = await scrape_pages(page, url, settings)
            finally:
                await page.close()

        assert result.errors == ()
        listings = result.listings
        assert [item.item_id for item in listings] == ["7789350181", "7991366385"]
        assert listings[0].title == "iPhone 17, 256 ГБ, SIM + eSIM"
        assert listings[0].price_min == 55000
        assert listings[0].price_max == 55000
        assert listings[0].price_unit is None
        assert listings[0].price_raw == "55\u00a0000\u00a0₽"
        assert listings[0].location == "Багратионовская, 6–10 мин."
        assert listings[0].params == "Новый, 6.9″"
        assert listings[0].description_preview == "Короткое описание объявления"
        assert listings[0].photos == (
            "https://c90.img.avito.st/image/test1",
            "https://c90.img.avito.st/image/test2",
        )
        assert listings[0].seller == Seller(
            name="TestSeller",
            url="https://www.avito.ru/brands/test",
            rating=5.0,
            reviews=2843,
            badges=("Реквизиты проверены",),
        )
        assert listings[0].date_text == "3 дня назад"
        assert listings[0].old_price == 60000
        assert listings[0].old_price_raw == "60\u00a0000\u00a0₽"
        assert listings[0].discount == "−10%"
        assert listings[1].price_min is None
        assert listings[1].price_max is None
        assert listings[1].price_raw == "Цена не указана"
        assert listings[1].seller is None
        assert listings[1].photos == ()
    finally:
        server.shutdown()
        server.server_close()


async def test_persistent_profile_keeps_cookies(tmp_path: Path) -> None:
    server, url = _serve()
    profile = tmp_path / "profile"
    settings = Settings(profile_dir=profile, delay_s=0, timeout_s=30)
    try:
        async with open_browser(settings) as browser:
            assert isinstance(browser, BrowserContext)
            page = browser.pages[0]
            await page.goto(url, wait_until="domcontentloaded")
            await browser.add_cookies(
                [{"name": "probe", "value": "1", "url": url, "expires": time.time() + 3600}]
            )
            await page.close()

        async with open_browser(settings) as browser:
            assert isinstance(browser, BrowserContext)
            cookies = await browser.cookies(url)
            assert any(cookie["name"] == "probe" and cookie["value"] == "1" for cookie in cookies)
    finally:
        server.shutdown()
        server.server_close()


async def test_open_browser_session_exits_when_page_closes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    server, url = _serve()
    profile = tmp_path / "profile"
    settings = Settings(profile_dir=profile, delay_s=0, timeout_s=30)
    real_open_browser = open_browser

    @asynccontextmanager
    async def closing_open_browser(
        settings: Settings,
    ) -> AsyncGenerator[Browser | BrowserContext]:
        async with real_open_browser(settings) as browser:

            async def close_later() -> None:
                assert isinstance(browser, BrowserContext)
                page = browser.pages[0]
                await page.wait_for_url(url)
                await page.wait_for_load_state("domcontentloaded")
                await asyncio.sleep(0.1)
                await page.close()

            task = asyncio.create_task(close_later())
            try:
                yield browser
            finally:
                task.cancel()

    monkeypatch.setattr(browser_module, "open_browser", closing_open_browser)
    try:
        await asyncio.wait_for(open_browser_session(url, settings), timeout=15)
    finally:
        server.shutdown()
        server.server_close()
