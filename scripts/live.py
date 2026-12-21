"""ITPE live mode. Keeps reports/live_nq.html current during the session.

Usage:
  python scripts/live.py "D:\\SierraChart\\Data"                         run until stopped (Ctrl+C)
  python scripts/live.py "D:\\SierraChart\\Data" --once                  write the page once and exit
  python scripts/live.py "D:\\SierraChart\\Data" --as-of "2026-12-17 09:42" --once
                                                                        replay a past moment (Pacific time)

Reads Sierra Chart's .scid files only. Writes only reports/live_nq.html in this project folder.
Sends nothing to Sierra Chart and places no orders.
"""

import argparse
import datetime as dt
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from itpe import config as C, live  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("data_dir")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--as-of", help='Pacific time to replay, "YYYY-MM-DD HH:MM"')
    ap.add_argument("--interval", type=int, default=30, help="seconds between updates")
    ap.add_argument("--out", default=str(ROOT / "reports" / "live_nq.html"))
    args = ap.parse_args()
    data_dir, out = Path(args.data_dir), Path(args.out)
    fixed = dt.datetime.strptime(args.as_of, "%Y-%m-%d %H:%M") if args.as_of else None
    val_file = ROOT / "data" / "validation_nq.json"
    validation = json.loads(val_file.read_text()) if val_file.exists() else None
    history = None
    print(f"ITPE live. Page: {out}\nReading Sierra files in {data_dir} (read-only). Stop with Ctrl+C.", flush=True)
    while True:
        now = fixed or live.pacific_now()
        day = live.trading_day(now)
        try:
            if history is None or history.day != day:
                live.write_page(live.waiting_page("starting", [f"Reading tick history for the session of {day}. This takes about a minute."], now, 10), out)
                print(f"[{now:%H:%M:%S}] Building history for the session of {day} ...", flush=True)
                history = live.build_history(data_dir, day, log=lambda *_: None)
                print(f"[{now:%H:%M:%S}] History ready: {history.n_sessions} sessions to {history.last_day}; "
                      f"volatility forecast {100 * history.v:.2f}%", flush=True)
            today = live.read_today(data_dir, day, now)
            open_at = dt.datetime.combine(day, dt.time(6, 30))
            if today is None:
                page = live.waiting_page("waiting for data", [f"No trades found yet for the session of {day}.",
                                                              "Check that Sierra Chart is running and connected."], now, args.interval)
                line = "no trades yet"
            elif now < open_at:
                import math
                page = live.waiting_page("waiting for the 06:30 open", [
                    f"Session of {day}. Contract file {today.source}.",
                    f"Overnight high so far {math.exp(today.on_high):,.2f}, low so far {math.exp(today.on_low):,.2f}.",
                    f"Last trade {today.last_tick:%H:%M:%S} at {today.last_price:,.2f}.",
                    f"Volatility forecast for the session {100 * history.v:.2f}%."], now, args.interval)
                line = f"before the open; last {today.last_price:,.2f}"
            else:
                payload = live.build_payload(history, today, now, validation, args.interval)
                page = live.render(payload)
                snap = payload["cases"][0]["snaps"][-1]
                line = f"{C.minute_to_clock(today.minute)} last {today.last_price:,.2f}; " + "; ".join(
                    f"{t['name']} {round(100 * t['pclose'])}%" for t in snap["targets"] if not t["touched"])
            live.write_page(page, out)
            print(f"[{now:%H:%M:%S}] {line}", flush=True)
        except Exception as exc:  # keep running; show the problem on the page and in the window
            print(f"[{now:%H:%M:%S}] problem: {type(exc).__name__}: {exc}", flush=True)
            live.write_page(live.waiting_page("problem", [f"{type(exc).__name__}: {exc}", "Live mode is still running and will try again."], now, args.interval), out)
            if args.once:
                raise
        if args.once:
            break
        time.sleep(args.interval)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("Stopped.")
