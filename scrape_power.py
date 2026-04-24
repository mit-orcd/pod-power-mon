#!/usr/bin/env python3
"""
MGHPCC Power Monitoring - Pod Energy Data Collector

Collects Even Side and Odd Side power totals from the MGHPCC energy
portal JSON API and saves them as a time series CSV.

Uses Playwright with a persistent browser context for authentication.
On first run, a browser window opens for CILogon login. The session
is saved so subsequent runs (including --headless) reuse it.

Usage:
    # First run (opens browser for login):
    python scrape_power.py --once

    # After first login, can run headless:
    python scrape_power.py --headless

    # Custom interval (default 300s = 5min):
    python scrape_power.py --interval 60

    # Single sample:
    python scrape_power.py --once

    # Different row/pod:
    python scrape_power.py --row 9 --pod B
"""

import argparse
import csv
import signal
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout

SCRIPT_DIR = Path(__file__).resolve().parent
BROWSER_DATA_DIR = SCRIPT_DIR / ".browser_data"
BASE_URL = "https://portal.mghpcc.org/energy/pod/"

DEFAULT_ROW = 9
DEFAULT_POD = "A"
DEFAULT_INTERVAL = 300      # seconds between samples
DEFAULT_OUTPUT = "power_data.csv"

CSV_FIELDS = [
    "timestamp",
    "row",
    "pod",
    "even_watts",
    "even_ia",
    "even_ib",
    "even_ic",
    "odd_watts",
    "odd_ia",
    "odd_ib",
    "odd_ic",
    "total_watts",
]

shutdown_requested = False

def handle_signal(signum, frame):
    global shutdown_requested
    shutdown_requested = True
    print("\nShutdown requested, finishing current sample...")

signal.signal(signal.SIGINT, handle_signal)
signal.signal(signal.SIGTERM, handle_signal)


def json_url(row=DEFAULT_ROW, pod=DEFAULT_POD):
    return f"{BASE_URL}?rownum={row}&podletter={pod}&rtype=json&alerts=true"


def html_url(row=DEFAULT_ROW, pod=DEFAULT_POD):
    return f"{BASE_URL}?rownum={row}&podletter={pod}"


def ensure_auth(context, row, pod):
    """Ensure we're authenticated. Returns True if auth succeeded."""
    page = context.new_page()
    try:
        page.goto(html_url(row, pod), wait_until="domcontentloaded")
        if "cilogon" in page.url or "authenticate" in page.url:
            print("=" * 60)
            print("AUTHENTICATION REQUIRED")
            print("Please log in through the browser window.")
            print("Waiting up to 5 minutes...")
            print("=" * 60)
            try:
                page.wait_for_url("**/energy/pod/**", timeout=300_000)
            except PlaywrightTimeout:
                print("ERROR: Login timed out.")
                return False
            print("Login successful!")
        return True
    finally:
        page.close()


def fetch_pod_json(context, row, pod):
    """Fetch pod data from the JSON API. Returns parsed dict or None."""
    page = context.new_page()
    try:
        resp = page.goto(json_url(row, pod), wait_until="domcontentloaded")
        if not resp or resp.status != 200:
            # Might need re-auth
            if resp and (resp.status == 302 or "cilogon" in page.url or "authenticate" in page.url):
                return "auth_needed"
            print(f"  API returned status {resp.status if resp else 'None'}")
            return None
        # Check if we got redirected to login
        if "cilogon" in page.url or "authenticate" in page.url:
            return "auth_needed"
        try:
            return resp.json()
        except Exception as e:
            print(f"  Failed to parse JSON: {e}")
            return None
    finally:
        page.close()


def compute_side_totals(cabinets):
    """Compute Even Side and Odd Side totals from cabinet data.

    bus_side_idx: 2 = even side, 1 = odd side
    Each cabinet has bus A and B, each with active_power and current_l{1,2,3}_hires.
    IA/IB/IC correspond to L1/L2/L3 currents summed across both buses.
    """
    sides = {
        2: {"watts": 0.0, "ia": 0.0, "ib": 0.0, "ic": 0.0},  # even (bus_side_idx=2)
        1: {"watts": 0.0, "ia": 0.0, "ib": 0.0, "ic": 0.0},  # odd  (bus_side_idx=1)
    }

    for cab in cabinets:
        data = cab.get("data", {})
        side_idx = data.get("bus_side_idx")
        if side_idx not in sides:
            continue

        side = sides[side_idx]
        for bus_key in ["A", "B"]:
            bus = data.get(bus_key, {})
            if not isinstance(bus, dict):
                continue
            side["watts"] += bus.get("active_power", 0.0)
            side["ia"] += bus.get("current_l1_hires", 0.0)
            side["ib"] += bus.get("current_l2_hires", 0.0)
            side["ic"] += bus.get("current_l3_hires", 0.0)

    return sides[2], sides[1]


def sample(context, row, pod):
    """Take one sample. Returns a dict of CSV fields or None."""
    result = fetch_pod_json(context, row, pod)

    if result == "auth_needed":
        print("  Session expired, re-authenticating...")
        if not ensure_auth(context, row, pod):
            return None
        result = fetch_pod_json(context, row, pod)
        if not isinstance(result, dict):
            return None

    if not isinstance(result, dict) or "cabinet" not in result:
        print(f"  Unexpected API response: {type(result)}")
        return None

    even, odd = compute_side_totals(result["cabinet"])

    even_watts = round(even["watts"])
    odd_watts = round(odd["watts"])

    return {
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "row": row,
        "pod": pod,
        "even_watts": even_watts,
        "even_ia": round(even["ia"], 1),
        "even_ib": round(even["ib"], 1),
        "even_ic": round(even["ic"], 1),
        "odd_watts": odd_watts,
        "odd_ia": round(odd["ia"], 1),
        "odd_ib": round(odd["ib"], 1),
        "odd_ic": round(odd["ic"], 1),
        "total_watts": even_watts + odd_watts,
    }


def write_csv_row(csv_path, data, write_header):
    with open(csv_path, "a", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        if write_header:
            writer.writeheader()
        writer.writerow(data)


def main():
    parser = argparse.ArgumentParser(
        description="MGHPCC Power Monitoring - Pod Energy Data Collector",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--interval", type=int, default=DEFAULT_INTERVAL,
                        help=f"Seconds between samples (default: {DEFAULT_INTERVAL})")
    parser.add_argument("--output", type=str, default=DEFAULT_OUTPUT,
                        help=f"Output CSV file (default: {DEFAULT_OUTPUT})")
    parser.add_argument("--row", type=int, default=DEFAULT_ROW,
                        help=f"Row number (default: {DEFAULT_ROW})")
    parser.add_argument("--pod", type=str, default=DEFAULT_POD,
                        help=f"Pod letter (default: {DEFAULT_POD})")
    parser.add_argument("--once", action="store_true",
                        help="Take a single sample and exit")
    parser.add_argument("--headless", action="store_true",
                        help="Run browser in headless mode (use after first login)")
    args = parser.parse_args()

    csv_path = SCRIPT_DIR / args.output
    write_header = not csv_path.exists()

    print(f"MGHPCC Power Monitor")
    print(f"  API:      {json_url(args.row, args.pod)}")
    print(f"  Output:   {csv_path}")
    print(f"  Interval: {args.interval}s")
    print(f"  Headless: {args.headless}")
    print()

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            str(BROWSER_DATA_DIR),
            headless=args.headless,
            viewport={"width": 1280, "height": 900},
        )

        # Check auth on startup
        test = fetch_pod_json(context, args.row, args.pod)
        if test == "auth_needed":
            if args.headless:
                print("ERROR: Authentication needed but running headless.")
                print("       Run once without --headless to log in first.")
                context.close()
                sys.exit(1)
            if not ensure_auth(context, args.row, args.pod):
                context.close()
                sys.exit(1)

        sample_count = 0
        while not shutdown_requested:
            data = sample(context, args.row, args.pod)

            if data:
                write_csv_row(csv_path, data, write_header)
                write_header = False
                sample_count += 1
                print(
                    f"[{data['timestamp']}] "
                    f"Even: {data['even_watts']:,}W  "
                    f"Odd: {data['odd_watts']:,}W  "
                    f"Total: {data['total_watts']:,}W  "
                    f"(sample #{sample_count})"
                )
            else:
                ts = datetime.now(timezone.utc).isoformat(timespec="seconds")
                print(f"[{ts}] Failed to get data - will retry next interval")

            if args.once:
                break

            elapsed = 0
            while elapsed < args.interval and not shutdown_requested:
                time.sleep(min(1, args.interval - elapsed))
                elapsed += 1

        print(f"\nDone. {sample_count} samples written to {csv_path}")
        try:
            context.close()
        except Exception:
            pass


if __name__ == "__main__":
    main()
