# avito-search-cli

Stateless CLI parser for Avito search result pages. Loads pages with Camoufox in headless Firefox mode, extracts listing cards, and outputs JSON, CSV, or a text table.

## Features

- Parses Avito search URLs across `1..100` pages via the `p` query parameter
- Normalizes Russian price texts: thousands separators, `₽`/`руб.`/`р.`, `от`, `млн`/`млрд`/`тыс`/`к`, `договорная`/`обмен`/`цена не указана`, `бесплатно`, and per-unit suffixes such as `/мес`, `в сутки`, `в час`, `/кг`, `за шт.`
- Deduplicates listings by numeric Avito item id and stops on empty pages or pages with no new items
- Supports `json`, `csv`, and `table` output to stdout or atomic `--output FILE`
- Optional `http`, `https`, or `socks5` proxy (credentials are redacted from error messages)
- Waits for Avito's HTTP 439 browser check to resolve; fails loudly on block or captcha pages

## Requirements

- Python 3.14 via `uv`
- Network access to `avito.ru` and the Camoufox browser download host on first setup

## Install

```bash
uv sync --frozen
uv run camoucat fetch
```

`camoucat fetch` downloads the Camoufox browser build (`camoucat` provides the CLI and geoip extra; browser calls use `camoucore`).

## Usage

```bash
uv run avito-search-cli "https://www.avito.ru/moskva?q=iphone"
uv run avito-search-cli "https://www.avito.ru/moskva?q=iphone" --pages 2 --format table
uv run avito-search-cli "https://www.avito.ru/moskva?q=iphone" --format csv --output listings.csv
uv run avito-search-cli "https://www.avito.ru/moskva?q=iphone" \
  --proxy "socks5://user:password@proxy.example:1080"
```

### Flags

| Option | Default | Meaning |
| --- | --- | --- |
| `url` | required | Avito search URL (`avito.ru` or subdomain; HTTP normalized to HTTPS) |
| `--pages N` | `1` | Pages to fetch (`1..100`) |
| `--proxy URL` | none | Proxy URL (overrides `AVITO_PROXY`) |
| `--format json\|table\|csv` | `json` | Output format |
| `--output FILE` | stdout | Write output atomically to `FILE` |
| `--timeout SECONDS` | `60` | Page navigation timeout |
| `--delay SECONDS` | `1` | Pause between pages |
| `--challenge-timeout SECONDS` | `60` | Wait for Avito's browser check |

### Environment variables

Also read from `.env`. CLI flags take precedence.

| Variable | Default | Meaning |
| --- | --- | --- |
| `AVITO_PROXY` | empty | Proxy URL |
| `AVITO_PAGES` | `1` | Pages to fetch |
| `AVITO_TIMEOUT_S` | `60` | Navigation timeout |
| `AVITO_SELECTOR_TIMEOUT_S` | `15` | Wait for listing cards |
| `AVITO_CHALLENGE_TIMEOUT_S` | `60` | Browser check timeout |
| `AVITO_DELAY_S` | `1` | Pause between pages |

## Output and exit codes

JSON output is an array of listing objects:

```json
[
  {
    "item_id": "7789350181",
    "title": "iPhone 17, 256 ГБ, SIM + eSIM",
    "price": 55000,
    "price_is_from": false,
    "price_unit": null,
    "url": "https://www.avito.ru/moskva/telefony/iphone_17_256_gb_sim_esim_7789350181?context=..."
  }
]
```

`price` is an integer number of rubles or `null`. `price_is_from` is `true` for prices starting with `от`. `price_unit` holds a normalized period or measure (`year`, `month`, `week`, `day`, `hour`, `kg`, `km`, `item`) or `null` when no unit was present. `договорная`, `обмен`, `торг`, and `цена не указана` produce `price: null`; `бесплатно` produces `price: 0`. Fractional rubles are rounded half up.

CSV uses the columns `item_id,title,price,price_is_from,price_unit,url`; table output renders `from 1200/month` style price cells and aligns columns by display width. Exit codes: `0` success, `1` URL/network/parse/block or output error, `2` invalid CLI or config.

## Checks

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

Integration test against a local HTTP server with a synthetic Avito page (requires `uv run camoucat fetch`):

```bash
uv run pytest -m integration
```

## Limitations

- Avito markup is not a stable API; selector or price format changes raise a parse error naming the item and raw price.
- Unsupported price texts fail loudly; unknown trailing text or ranges such as `до 5 000 ₽` are not guessed.
- Anti-bot blocking depends on IP reputation and request rate; use a proxy for repeated runs.
- A failure on any page aborts the run with exit code `1`; listings from earlier pages are not written.
- Search result pages only: does not open individual listings or persist state between runs.
- The integration test is not part of CI; run it locally after `uv run camoucat fetch`.

## License

[MIT](LICENSE)
