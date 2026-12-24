# avito-search-cli

Stateless CLI parser for Avito search result pages. Loads pages with Camoufox in headless Firefox mode, extracts listing cards, and outputs plain lines or a JSON document.

![avito-search-cli --plain output in the default blue dark theme](docs/media/plain-dark.png)

Preview renders for `plain` and `json` in all three color themes (blue default, orange, green) and both polarities live in `docs/media/` (`plain-dark.png`, `json-light.png`, `plain-orange-dark.png`, `json-green-light.png`, and so on).

## Features

- Parses Avito search URLs from page `1` through `100` via the `p` query parameter; `--pages-from` sets the starting page
- Normalizes Russian price texts: thousands separators, `₽`/`руб.`/`р.`, `от`, `до`, ranges, `млн`/`млрд`/`тыс`/`к`, `договорная`/`обмен`/`цена не указана`, `бесплатно`, trailing `за всё`, and per-unit suffixes such as `/мес`, `в сутки`, `в час`, `/кг`, `за шт.`, `за погонный метр`, `за м²`, `/куб.м`
- Preserves the original price text in `price_raw`; an unrecognized price keeps the listing and adds a `price` error instead of aborting the run
- Deduplicates listings by numeric Avito item id and stops on empty pages or pages with no new items
- Returns per-page listings together with `requested_pages` and `stop_reason`; fewer pages than requested stop cleanly with exit code `0`
- Stops pagination on the first page error and keeps listings from earlier pages in the output
- Retries transient page failures with exponential backoff and jitter
- Collects card-level fields without extra listing requests: `location`, `params`, `description_preview`, `photos`, nested `seller`, `date_text`, `old_price`, `old_price_raw`, `discount`
- Default pause between pages is `3` seconds to reduce IP rate limiting
- `--limit N` caps returned listings and stops pagination once the limit is reached
- `--plain` line-oriented output (default) and `--json` document with `requested_pages`, `stop_reason`, `pages`, and `errors`
- Optional `http`, `https`, or `socks5` proxy (credentials are redacted from error messages)
- Optional persistent browser profile via `--profile-dir`; `--open-browser` opens a browser without parsing, `--headful` shows the window for manual login
- Waits for Avito's HTTP 439 browser check to resolve; reports block and captcha pages as errors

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
uv run avito-search-cli "https://www.avito.ru/moskva?q=iphone" --pages 2 --json
uv run avito-search-cli "https://www.avito.ru/moskva?q=iphone" --pages 2 --pages-from 5 --json
uv run avito-search-cli "https://www.avito.ru/moskva?q=iphone" --json --output listings.json
uv run avito-search-cli "https://www.avito.ru/moskva?q=iphone" --limit 1 --json
uv run avito-search-cli "https://www.avito.ru/moskva?q=iphone" \
  --proxy "socks5://user:password@proxy.example:1080"
uv run avito-search-cli --profile-dir local/avito-profile --open-browser --headful
uv run avito-search-cli --profile-dir local/avito-profile "https://www.avito.ru/moskva?q=iphone" --json
```

### Flags

| Option | Default | Meaning |
| --- | --- | --- |
| `url` | required | Avito search URL (`avito.ru` or subdomain; HTTP normalized to HTTPS) |
| `--pages N` | `1` | Pages to fetch (`1..100`) |
| `--pages-from N` | URL `p` or `1` | First page number (`1..100`); overrides `p` in URL |
| `--limit N` | none | Maximum listings to return (`>=1`); stops after the listing cap is reached |
| `--profile-dir DIR` | none | Persistent browser profile directory for cookies and login state |
| `--open-browser` | no | Open browser and wait until the window is closed; does not parse |
| `--headless` | yes | Run browser without a window |
| `--headful` | no | Show the browser window; mutually exclusive with `--headless` |
| `--proxy URL` | none | Proxy URL (overrides `AVITO_PROXY`) |
| `--plain` | yes | One line per listing and one `error:` line per error |
| `--json` | no | JSON document with `requested_pages`, `stop_reason`, `pages`, and `errors` |
| `--output FILE` | stdout | Write output atomically to `FILE` |
| `--timeout SECONDS` | `60` | Page navigation timeout |
| `--delay SECONDS` | `3` | Pause between pages |
| `--challenge-timeout SECONDS` | `60` | Wait for Avito's browser check |
| `--selector-timeout SECONDS` | `15` | Wait for listing cards |
| `--retries N` | `2` | Retry attempts per page after transient failures |
| `--backoff SECONDS` | `1` | Base retry backoff delay |
| `--backoff-factor FACTOR` | `2` | Retry backoff multiplier |
| `--max-backoff SECONDS` | `30` | Maximum retry backoff delay |
| `--backoff-jitter FRACTION` | `0.25` | Random jitter fraction added to retry backoff, `0..1` |

`--plain` and `--json` are mutually exclusive.

### Environment variables

Also read from `.env`. CLI flags take precedence.

| Variable | Default | Meaning |
| --- | --- | --- |
| `AVITO_PROXY` | empty | Proxy URL |
| `AVITO_PROFILE_DIR` | empty | Persistent browser profile directory |
| `AVITO_HEADLESS` | `true` | Set `false` to show the browser window |
| `AVITO_PAGES` | `1` | Pages to fetch |
| `AVITO_PAGES_FROM` | unset | First page number; overrides `p` in URL |
| `AVITO_LIMIT` | unset | Maximum listings to return |
| `AVITO_TIMEOUT_S` | `60` | Navigation timeout |
| `AVITO_SELECTOR_TIMEOUT_S` | `15` | Wait for listing cards |
| `AVITO_CHALLENGE_TIMEOUT_S` | `60` | Browser check timeout |
| `AVITO_DELAY_S` | `3` | Pause between pages |
| `AVITO_RETRIES` | `2` | Retry attempts per page |
| `AVITO_RETRY_BACKOFF_S` | `1` | Base retry backoff delay |
| `AVITO_RETRY_BACKOFF_FACTOR` | `2` | Retry backoff multiplier |
| `AVITO_RETRY_MAX_BACKOFF_S` | `30` | Maximum retry backoff delay |
| `AVITO_RETRY_JITTER` | `0.25` | Random jitter fraction, `0..1` |

### Persistent profile and browser mode

`--profile-dir DIR` launches Camoufox with a persistent Firefox profile, so cookies and a logged-in Avito session survive between runs. The directory is created with mode `0700` when missing; keep it private and inside `local/` when working from the repository.

To log in manually, open the browser and wait until you close the window:

```bash
uv run avito-search-cli --profile-dir local/avito-profile --open-browser --headful
```

`--open-browser` does not parse listings and accepts an optional Avito URL; without it the browser opens on an empty page. Close the browser window to exit. Later runs with the same `--profile-dir` are headless by default and reuse the saved session. `--headful` also works for normal parsing runs to watch the browser window.

### Retries and backoff

A page is retried up to `--retries` additional times on transient failures: navigation and timeout errors, page parse errors, HTTP `408`, `429`, and `5xx`. Blocked pages, captcha challenges, and other `4xx` responses are not retried.

The delay before the next attempt is `min(max_backoff, backoff * factor^(attempt - 1))`, multiplied by `1 + random(0, jitter)` and capped at `max_backoff`.

## Output

`--json` always prints one JSON document. A valid response looks like this:

```json
{
  "requested_pages": 1,
  "stop_reason": "completed",
  "pages": [
    {
      "page": 1,
      "url": "https://www.avito.ru/moskva?q=iphone",
      "status": "ok",
      "listings": [
        {
          "item_id": "8305954550",
          "title": "iPhone 18 Pro, 256 ГБ, SIM + eSIM",
          "price_min": 93990,
          "price_max": 93990,
          "price_unit": null,
          "price_raw": "93 990 ₽",
          "url": "https://www.avito.ru/moskva/telefony/iphone_18_pro_256_gb_sim_esim_8305954550?context=...",
          "location": "Савёловская, до 5 мин.",
          "params": "Новый, 6.3″",
          "description_preview": "Oригиhaльный Нobый Неактивированный. Акция Поkупaйтe С Выгoдой Тrаdе IN. Тrаdе IN Это обмен стаpoгo тeлефонa нa нoвый. Haпиши нaм прямо ceйчас и узнaй свою пepcонaльную скидку. Условия в трейд-Ин. IPhone 18 Pro, 256 ГБ. Цвeт: Бордовый (Burgundy...",
          "photos": [
            "https://20.img.avito.st/image/1/1.zKwsMbaAYEU6kcJEOHaeljSRYkGehmRFnuEBQZ4yYeeZkmRfOpHCRJo._rfllONv-JZP9IV_XEQGIHYEdBbeBTXsE7ydyzaZhGQ?cqp=2.2LhnDdKx1gU5sZ7QAbwhSdJoeYt5K_KL9JwGcCXpGrDVbBxJ1yJf9Jn7hY3rGWaiHtSha9zz1w=="
          ],
          "seller": {
            "name": "SmartShop",
            "url": "https://www.avito.ru/brands/i132085070",
            "rating": 5.0,
            "reviews": 2253,
            "badges": ["Реквизиты проверены", "яПомогаю"]
          },
          "date_text": null,
          "old_price": null,
          "old_price_raw": null,
          "discount": null
        }
      ]
    }
  ],
  "errors": []
}
```

A response with errors has the same envelope:

```json
{
  "requested_pages": 3,
  "stop_reason": "page_error",
  "pages": [
    {
      "page": 1,
      "url": "https://www.avito.ru/moskva?q=iphone",
      "status": "ok",
      "listings": [
        {
          "item_id": "7789350181",
          "title": "iPhone 17, 256 ГБ, SIM + eSIM",
          "price_min": null,
          "price_max": null,
          "price_unit": null,
          "price_raw": "цена по акции",
          "url": "https://www.avito.ru/moskva/telefony/iphone_17_256_gb_sim_esim_7789350181?context=...",
          "location": null,
          "params": null,
          "description_preview": null,
          "photos": [],
          "seller": null,
          "date_text": null,
          "old_price": null,
          "old_price_raw": null,
          "discount": null
        }
      ]
    },
    {
      "page": 2,
      "url": "https://www.avito.ru/moskva?q=iphone&p=2",
      "status": "error",
      "listings": []
    }
  ],
  "errors": [
    {
      "type": "price",
      "item_id": "7789350181",
      "url": "https://www.avito.ru/moskva/telefony/iphone_17_256_gb_sim_esim_7789350181",
      "message": "unrecognized price format: 'цена по акции'"
    },
    {
      "type": "page",
      "page": 2,
      "url": "https://www.avito.ru/moskva?q=iphone&p=2",
      "message": "HTTP 500 for https://www.avito.ru/moskva?q=iphone&p=2"
    }
  ]
}
```

Top-level fields:

- `requested_pages`: number of pages requested via `--pages`
- `stop_reason`: `completed`, `limit`, `empty`, `repeated`, `page_error`, or `fatal`; `limit` means the `--limit` cap stopped collection before every remaining listing or page was returned
- `pages`: fetched pages in order, each with the actual Avito `page` number, `url`, `status` (`ok`, `empty`, `repeated`, or `error`), and `listings`
- `errors`: price, page, and fatal errors

`--pages 3 --pages-from 5` fetches pages 5, 6, and 7, and the `page` fields in `pages` are 5, 6, and 7. Without `--pages-from`, the starting page comes from `p` in the URL, or `1` when absent.

Each listing appears only on the first page where it was found; duplicates on later pages are dropped. A terminal empty, repeated, or failed page is still included in `pages` with empty `listings`. If 100 pages are requested but only 60 exist, page 61 is reported as `empty`, `stop_reason` is `empty`, `pages` contains 61 entries (60 `ok` and one `empty`), `errors` is empty, and the exit code is `0`.

Error objects have one of three shapes:

- `{"type": "price", "item_id": ..., "url": ..., "message": ...}` for an unrecognized price; the listing stays in its page's `listings` with `price_min` and `price_max` set to `null`
- `{"type": "page", "page": N, "url": ..., "message": ...}` for a failed page; pagination stops and earlier pages remain in `pages`
- `{"type": "fatal", "message": ...}` for errors before any page could be processed, such as an invalid URL or browser launch failure

`--plain` prints `page N <url>` for each page, then one compact tab-separated line per listing (`item_id`, price, `title`, `url`), followed by `error:` lines. Price rendering uses `55000`, `от 5000`, `0-5000`, `5000/month`, or `price_raw` when the price was not parsed. Errors and page headers are written into the same output stream or `--output` file. Full card fields are available in `--json`.

### Card fields

These fields are extracted from the search result card only, without opening listing pages:

- `location`: free-form location text from `item-location`, for example `Савёловская, до 5 мин.`; this is not a structured address or separate metro field
- `params`: short characteristics preview from `item-specific-params`, for example `Новый, 6.9″`
- `description_preview`: truncated description snippet from the current card layout; relies on the inline `--module-max-lines-size` style and is not the full description
- `photos`: list of photo URLs exposed by the card slider; a preview set, not necessarily the full listing gallery
- `seller`: nested object `{"name", "url", "rating", "reviews", "badges"}` or `null`; `url` is the normalized Avito profile URL, `rating` is a number or `null`, `reviews` is an integer count or `null`
- `date_text`: relative date text such as `3 дня назад` when present; only some cards show it
- `old_price`, `old_price_raw`, `discount`: old price, its source text, and discount label such as `−5%` when present

Not collected without additional listing requests: views, full description, full characteristics, exact publication timestamp, coordinates or exact address, and a separate metro field.

### Price fields

- exact `55 000 ₽`: `price_min = 55000`, `price_max = 55000`
- `от 5 000 ₽`: `price_min = 5000`, `price_max = null`
- `до 5 000 ₽`: `price_min = 0`, `price_max = 5000`
- `от 1 000 до 5 000 ₽` or `1 000-5 000 ₽`: `price_min = 1000`, `price_max = 5000`
- `договорная`, `обмен`, `торг`, `цена не указана`: `price_min = null`, `price_max = null`, source kept in `price_raw`
- `бесплатно`: `price_min = 0`, `price_max = 0`
- trailing `за всё` or `за комплект` is treated as a total marker and removed without setting `price_unit`
- `price_unit` is one of `year`, `month`, `week`, `day`, `hour`, `kg`, `km`, `item`, `linear_meter`, `square_meter`, `cubic_meter`, or `null`
- fractional rubles are rounded half up
- `price_raw` keeps the visible price text from the listing card (for example `77 000 ₽` with non-breaking spaces), falling back to the meta price content when the visible text is empty

### Exit codes

- `0`: no errors
- `1`: one or more errors, including partial results, price errors, or a fatal runtime error
- `2`: invalid CLI or configuration; with `--json` the fatal error is still inside the JSON document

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

Live test against one real Avito iPhone search page through Camoufox (requires network and `uv run camoucat fetch`):

```bash
uv run pytest -m live
```

The live test fails with a list of invalid listings or parser errors. If Avito blocks the request or the network times out, it is skipped with the exact reason instead of passing silently.

## Limitations

- Avito markup is not a stable API; selector changes produce a `page` error.
- Unrecognized price texts are preserved in `price_raw` with `price_min`/`price_max` set to `null` and reported as `price` errors; the run continues.
- Anti-bot blocking depends on IP reputation and request rate; use a proxy for repeated runs.
- Pagination stops on the first failed page; listings from earlier pages are still written.
- If fewer pages exist than requested, parsing stops on the empty or repeated page with exit code `0`; `stop_reason` and `pages` show where and why.
- Retries cover transient page failures only; blocked pages and captcha challenges are reported without retrying.
- `location` and `params` are free-form previews; structured address/metro, views, full description and full characteristics require opening individual listings, which this CLI does not do.
- `description_preview` depends on the current card layout style and may disappear if Avito changes markup.
- Search result pages only: does not open individual listings or persist state between runs.
- Integration and live tests are not part of CI; run them locally after `uv run camoucat fetch`.

## License

[MIT](LICENSE)
