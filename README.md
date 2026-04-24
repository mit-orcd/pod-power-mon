# MGHPCC Power Monitoring

Collects time series power data (watts and per-phase currents) from the
MGHPCC energy portal for a given row and pod. Outputs Even Side and Odd Side
totals to a CSV file at a configurable interval.

Data is fetched from the portal's JSON API using a Playwright-managed Chromium
browser. Authentication is handled via CILogon -- on first run a browser window
opens for you to log in. The session is persisted locally so subsequent runs
(including headless) reuse it without re-authentication.

## Installation

Requires Python 3.10+.

    cd monitoring
    python3 -m venv .venv
    source .venv/bin/activate
    pip install -r requirements.txt
    playwright install chromium

## Authentication (first run)

Run the script once **without** `--headless` so a browser window opens:

    python scrape_power.py --once

Complete the CILogon login in the browser. Once authenticated the session is
saved to `.browser_data/` and future runs can use `--headless`.

If the session later expires, run without `--headless` again to re-authenticate.

## Usage

Activate the virtual environment:

    source .venv/bin/activate

Single sample, headless (after first login):

    python scrape_power.py --once --headless

Continuous collection every 5 minutes (default interval):

    python scrape_power.py --headless

Continuous collection every 60 seconds:

    python scrape_power.py --interval 60 --headless

Different row/pod:

    python scrape_power.py --row 9 --pod B --headless

Custom output file:

    python scrape_power.py --output row9_podA.csv --headless

Press `Ctrl+C` to stop continuous collection gracefully.

**Example output from a continuous run:**

    $ python scrape_power.py --interval 60 --headless
    MGHPCC Power Monitor
      API:      https://portal.mghpcc.org/energy/pod/?rownum=9&podletter=A&rtype=json&alerts=true
      Output:   /home/user/monitoring/power_data.csv
      Interval: 60s
      Headless: True

    [2026-04-24T18:35:17+00:00] Even: 327,475W  Odd: 285,123W  Total: 612,598W  (sample #1)
    [2026-04-24T18:36:18+00:00] Even: 326,190W  Odd: 283,988W  Total: 610,178W  (sample #2)
    [2026-04-24T18:37:19+00:00] Even: 325,926W  Odd: 283,081W  Total: 609,007W  (sample #3)
    ^C
    Shutdown requested, finishing current sample...

    Done. 3 samples written to /home/user/monitoring/power_data.csv

## Options

| Flag | Default | Description |
|------|---------|-------------|
| `--interval SECONDS` | 300 | Seconds between samples |
| `--output FILE` | `power_data.csv` | Output CSV path |
| `--row N` | 9 | Row number |
| `--pod LETTER` | A | Pod letter (A, B, or C) |
| `--once` | off | Take a single sample and exit |
| `--headless` | off | Run browser without a visible window |

## CSV Output

Data is appended to the output CSV with these columns:

| Column | Description |
|--------|-------------|
| `timestamp` | ISO 8601 UTC timestamp |
| `row` | Row number |
| `pod` | Pod letter |
| `even_watts` | Even side total power (W) |
| `even_ia` | Even side phase A current (A) |
| `even_ib` | Even side phase B current (A) |
| `even_ic` | Even side phase C current (A) |
| `odd_watts` | Odd side total power (W) |
| `odd_ia` | Odd side phase A current (A) |
| `odd_ib` | Odd side phase B current (A) |
| `odd_ic` | Odd side phase C current (A) |
| `total_watts` | Combined even + odd power (W) |

**Example row:**

    2026-04-24T18:35:17+00:00,9,A,327475,483.4,508.8,465.4,285123,426.4,386.3,434.4,612598

## Files

| Path | Purpose |
|------|---------|
| `scrape_power.py` | Main collector script |
| `requirements.txt` | Python dependencies |
| `.venv/` | Python virtual environment |
| `.browser_data/` | Playwright persistent browser profile (auth cookies) |
| `power_data.csv` | Default output file |
