# avito-watch-bot

CLI parser for Avito search result pages. It loads pages with Camoufox in headless
Firefox mode, extracts listing cards, and prints them as JSON, CSV, or a text table.

## Requirements

- Python 3.14 via `uv`
- Internet access to `avito.ru` and to the browser download host on first setup
- Optional proxy with `http`, `https`, or `socks5` scheme

## Install

```bash
uv sync --frozen
uv run camoucat fetch
```

`camoucat fetch` downloads the Camoufox browser build. Camoufox is distributed through
the `camoucat` package since 0.5; `AsyncCamoufox` is its browser API.

## Usage

```bash
uv run avito-watch-bot "https://www.avito.ru/moskva?q=iphone"
```

Examples:

```bash
# Two pages as a table
uv run avito-watch-bot "https://www.avito.ru/moskva?q=iphone" --pages 2 --format table

# Save CSV
uv run avito-watch-bot "https://www.avito.ru/moskva?q=iphone" --format csv --output listings.csv

# Use a proxy
uv run avito-watch-bot "https://www.avito.ru/moskva?q=iphone" \
  --proxy "socks5://user:password@proxy.example:1080"
```

Options:

| Option | Default | Meaning |
|---|---|---|
| `url` | required | Avito search URL |
| `--pages N` | `1` | Number of result pages to fetch, 1 to 100 |
| `--proxy URL` | none | Proxy URL, overrides `AVITO_PROXY` |
| `--format json\|table\|csv` | `json` | Output format |
| `--output FILE` | stdout | Write output to `FILE` atomically |
| `--timeout SECONDS` | `60` | Page navigation timeout |
| `--delay SECONDS` | `1` | Pause between pages |
| `--challenge-timeout SECONDS` | `60` | Wait for Avito's browser check to finish |

Environment variables (also read from `.env`):

| Variable | Default | Meaning |
|---|---|---|
| `AVITO_PROXY` | empty | Proxy URL |
| `AVITO_PAGES` | `1` | Number of pages |
| `AVITO_TIMEOUT_S` | `60` | Navigation timeout |
| `AVITO_SELECTOR_TIMEOUT_S` | `15` | Wait for listing cards |
| `AVITO_CHALLENGE_TIMEOUT_S` | `60` | Wait for the browser check |
| `AVITO_DELAY_S` | `1` | Pause between pages |

CLI flags override environment variables. Proxy credentials are never printed; errors
report only the failure reason.

## Behavior

- The URL must point to `avito.ru` or a subdomain; HTTP is normalized to HTTPS.
- Additional pages are requested by setting the `p` query parameter.
- Listings are deduplicated by their numeric Avito item id.
- Pagination stops on an empty result page or a page that adds no new listings.
- HTTP 439 and the "проверка безопасности" page are Avito's proof-of-work browser check;
  the parser waits for the page script to finish and reload with results.
- A block or captcha page raises an error and exits with code 1 instead of returning an
  empty list.
- Exit codes: `0` success, `1` URL/network/parse/block error, `2` invalid CLI or
  configuration.

JSON output is an array of objects:

```json
[
  {
    "item_id": "7789350181",
    "title": "iPhone 17, 256 ГБ, SIM + eSIM",
    "price": 55000,
    "url": "https://www.avito.ru/moskva/telefony/iphone_17_256_gb_sim_esim_7789350181?context=..."
  }
]
```

`price` is an integer number of rubles or `null` when the price is not listed.

## Development

```bash
uv run ruff format --check .
uv run ruff check .
uv run ty check
uv run pytest
uv run deptry .
uv run pip-audit \
  --ignore-vuln PYSEC-2026-4403 \
  --ignore-vuln PYSEC-2026-4404 \
  --ignore-vuln PYSEC-2026-4405 \
  --ignore-vuln PYSEC-2026-4406
```

The ignored advisories affect `orjson 3.13.0`, a transitive dependency of `fpgen`;
no fixed release exists yet.

The integration test launches the real Camoufox headless browser against a local HTTP
server with a synthetic Avito page:

```bash
uv run camoucat fetch
uv run pytest -m integration
```

## Limitations

- Avito markup is not a stable API; selector or price format changes fail loudly with a
  parse error.
- Anti-bot blocking depends on the IP address and request pattern. Use a proxy for
  repeated runs.
- The parser reads search result pages only; it does not open individual listings or
  persist state between runs.
