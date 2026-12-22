from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from avito_search_cli.browser import open_browser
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
