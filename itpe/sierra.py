"""Read Sierra Chart intraday files (.scid) and build sessions for the engine.

Read-only: files are opened with a read-only memory map and nothing in the
Sierra folder is written.

A .scid file has a 56-byte header and 40-byte records: a timestamp in
microseconds since 1899-12-30 UTC, four floats (open, high, low, close), and
four counts (trades, volume, bid volume, ask volume). In tick files the close
is the trade price and the high and low carry the ask and bid, so only the
close and the volume are used here.

Sessions follow the owner's definition: 06:30 to 14:00 Pacific. The overnight
segment runs from the 15:00 Pacific reopen on the previous calendar day to
06:30. For each date the contract file with the most session volume is used,
which follows the roll without a calendar. Prices are never back-adjusted.
"""

import datetime as dt
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import config as C
from .sim import Sessions

RECORD = np.dtype([("t", "<i8"), ("o", "<f4"), ("h", "<f4"), ("l", "<f4"), ("c", "<f4"),
                   ("n", "<u4"), ("v", "<u4"), ("bv", "<u4"), ("av", "<u4")])
EPOCH = dt.datetime(1899, 12, 30)
US_PER_MIN = 60_000_000
MIN_TRADED_SHARE = 0.90     # a session needs trades in at least this share of its minutes
MAX_MINUTE_MOVE = 0.03      # a one-minute move beyond this marks the session as having a bad tick
CASH_MINUTES = C.CASH_CLOSE_MINUTE   # the cash session is 06:30 to 13:00 Pacific
PROFILE_SESSIONS = 5        # completed sessions in the volume profile
PROFILE_ROW_TICKS = 4       # ticks per price row, as in the owner's NQ Levels Context study
TICK = 0.25
VALUE_AREA_SHARE = 0.70


def contract_code(name: str) -> str | None:
    """'NQZ26-CME.scid', 'NQZ6.CME.scid' and 'NQZ26_FUT_CME.scid' are all contract 'Z26'."""
    m = re.match(r"^NQ([HMUZ])(\d{1,2})", name)
    if not m:
        return None
    year = int(m.group(2))
    return f"{m.group(1)}{year if year >= 10 else 20 + year}"


def value_area(row0: int, counts: np.ndarray, share: float = VALUE_AREA_SHARE) -> tuple[float, float, float]:
    """Point of control, value area high, value area low, as prices.

    The value area starts at the busiest row and grows one row at a time
    toward whichever neighbour has more volume, until it holds `share` of the
    total. The point of control is reported at the middle of its row, the
    value area high at the top tick of its row, the low at the bottom tick.
    """
    width = PROFILE_ROW_TICKS * TICK
    i = int(np.argmax(counts))
    lo = hi = i
    acc, total = float(counts[i]), float(counts.sum())
    while acc < share * total:
        up = counts[hi + 1] if hi + 1 < len(counts) else -1.0
        dn = counts[lo - 1] if lo > 0 else -1.0
        if up < 0 and dn < 0:
            break
        if up >= dn:
            hi += 1
            acc += up
        else:
            lo -= 1
            acc += dn
    poc = (row0 + i) * width + (width - TICK) / 2
    return poc, (row0 + hi) * width + (width - TICK), (row0 + lo) * width


def _nth_sunday(year: int, month: int, n: int) -> dt.date:
    d = dt.date(year, month, 1)
    d += dt.timedelta(days=(6 - d.weekday()) % 7)
    return d + dt.timedelta(weeks=n - 1)


def pacific_utc_offset_hours(day: dt.date) -> int:
    """UTC offset of US Pacific time at 06:30 on `day` (-7 in daylight time, -8 otherwise)."""
    return -7 if _nth_sunday(day.year, 3, 2) <= day < _nth_sunday(day.year, 11, 1) else -8


def session_open_minute(day: dt.date) -> int:
    """Minutes since the .scid epoch, UTC, of 06:30 Pacific on `day`."""
    local = dt.datetime.combine(day, dt.time(6, 30))
    utc = local - dt.timedelta(hours=pacific_utc_offset_hours(day))
    return int((utc - EPOCH).total_seconds() // 60)


@dataclass
class MinuteBars:
    """One-minute bars from one file, only for minutes that had trades."""

    name: str
    minute: np.ndarray   # minutes since epoch, UTC, increasing
    open: np.ndarray
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray
    volume: np.ndarray
    scale: float         # divisor applied to raw prices (100 for the scaled symbol format)
    profiles: dict = field(default_factory=dict)   # date -> (first row, volume by price row) for the whole trading day
    cash: dict = field(default_factory=dict)       # date -> (high, low, close) of the 06:30 to 13:00 cash session


def read_minute_bars(path: str | Path, since_minute: int | None = None, until_us: int | None = None) -> MinuteBars | None:
    """One-minute bars from a .scid file.

    `since_minute` reads only the records from that minute on (minutes since
    the epoch, UTC), found by bisection so a large file is not read whole.
    `until_us` drops records after that time (microseconds since the epoch),
    which lets a past moment be replayed.
    """
    path = Path(path)
    size = path.stat().st_size
    with open(path, "rb") as fh:
        head = fh.read(56)
        if size < 56 + 40 or head[:4] != b"SCID":
            return None
        header_size = int.from_bytes(head[4:8], "little")
        record_size = int.from_bytes(head[8:12], "little")
        if record_size != RECORD.itemsize:
            return None
        n = (size - header_size) // record_size
        first = 0
        if since_minute is not None:
            target, lo, hi = since_minute * US_PER_MIN, 0, n
            while lo < hi:
                mid = (lo + hi) // 2
                fh.seek(header_size + mid * record_size)
                if int.from_bytes(fh.read(8), "little", signed=True) < target:
                    lo = mid + 1
                else:
                    hi = mid
            first = lo
    if first >= n:
        return None
    rec = np.memmap(path, dtype=RECORD, mode="r", offset=header_size + first * record_size, shape=(n - first,))
    if until_us is not None:
        rec = rec[: int(np.searchsorted(np.asarray(rec["t"]), until_us, side="right"))]
        if len(rec) == 0:
            return None
    price = np.asarray(rec["c"], dtype=np.float64)
    t = np.asarray(rec["t"])
    vol = np.asarray(rec["v"], dtype=np.float64)
    ok = np.isfinite(price) & (price > 0)
    price, t, vol = price[ok], t[ok], vol[ok]
    if price.size == 0:
        return None
    order_ok = np.all(np.diff(t) >= 0)
    if not order_ok:
        idx = np.argsort(t, kind="stable")
        price, t, vol = price[idx], t[idx], vol[idx]
    scale = 100.0 if np.median(price[:: max(1, price.size // 10000)]) > 200_000 else 1.0
    price = price / scale
    minute = t // US_PER_MIN
    starts = np.flatnonzero(np.diff(minute, prepend=minute[0] - 1))
    ends = np.append(starts[1:], price.size) - 1
    bars = MinuteBars(
        path.name, minute[starts], price[starts], np.maximum.reduceat(price, starts),
        np.minimum.reduceat(price, starts), price[ends], np.add.reduceat(vol, starts), scale,
    )
    # Volume by price for each trading day (15:00 Pacific the day before to 14:00), and the
    # cash session's high, low and close. These feed levels for the following sessions.
    width = PROFILE_ROW_TICKS * TICK
    day = (EPOCH + dt.timedelta(minutes=int(minute[0]))).date()
    last = (EPOCH + dt.timedelta(minutes=int(minute[-1]))).date()
    while day <= last:
        if day.weekday() < 5:
            o = session_open_minute(day)
            a, b = np.searchsorted(minute, [o - C.OVERNIGHT_MINUTES, o + C.MINUTES])
            if b > a:
                rows = np.floor(price[a:b] / width + 1e-9).astype(np.int64)
                r0 = int(rows.min())
                bars.profiles[day] = (r0, np.bincount(rows - r0, weights=vol[a:b]))
            ca, cb = np.searchsorted(bars.minute, [o, o + CASH_MINUTES])
            if cb > ca:
                bars.cash[day] = (float(bars.high[ca:cb].max()), float(bars.low[ca:cb].min()), float(bars.close[cb - 1]))
        day += dt.timedelta(days=1)
    return bars


@dataclass
class DaySession:
    day: dt.date
    source: str
    volume: float
    traded_minutes: int
    open: float
    close: np.ndarray   # (MINUTES,)
    high: np.ndarray
    low: np.ndarray
    on_high: float
    on_low: float


def sessions_from_bars(bars: MinuteBars) -> tuple[list[DaySession], list[tuple[dt.date, str]]]:
    """All sessions this file can supply, and the dates it had to skip with the reason."""
    out, skipped = [], []
    first = (EPOCH + dt.timedelta(minutes=int(bars.minute[0]))).date()
    last = (EPOCH + dt.timedelta(minutes=int(bars.minute[-1]))).date()
    day = first
    while day <= last:
        if day.weekday() < 5:
            o = session_open_minute(day)
            a, b = np.searchsorted(bars.minute, [o, o + C.MINUTES])
            if b > a:
                traded = b - a
                on_a = np.searchsorted(bars.minute, o - C.OVERNIGHT_MINUTES)
                if traded < MIN_TRADED_SHARE * C.MINUTES:
                    skipped.append((day, f"only {traded} of {C.MINUTES} minutes traded (holiday, half day, or gap in data)"))
                elif on_a == a:
                    skipped.append((day, "no overnight trades"))
                else:
                    pos = bars.minute[a:b] - o
                    close = np.full(C.MINUTES, np.nan)
                    close[pos] = bars.close[a:b]
                    # Minutes without trades carry the last price forward, flat.
                    filled = np.where(np.isnan(close), 0, np.arange(C.MINUTES))
                    np.maximum.accumulate(filled, out=filled)
                    first_px = bars.open[a]
                    close = close[filled]
                    close[np.isnan(close)] = first_px          # before the first trade of the session
                    high, low = close.copy(), close.copy()
                    high[pos], low[pos] = bars.high[a:b], bars.low[a:b]
                    path = np.concatenate([[first_px], close])
                    if np.abs(np.diff(np.log(path))).max() > MAX_MINUTE_MOVE:
                        skipped.append((day, "a one-minute move over 3 percent (bad tick)"))
                    else:
                        out.append(DaySession(day, bars.name, float(bars.volume[a:b].sum()), int(traded), float(first_px),
                                              close, high, low, float(bars.high[on_a:a].max()), float(bars.low[on_a:a].min())))
        day += dt.timedelta(days=1)
    return out, skipped


@dataclass
class RealSessions:
    sessions: Sessions
    days: list[dt.date]
    sources: list[str]
    skipped: list[tuple[dt.date, str]]
    files: list[tuple[str, int, float]]   # name, sessions supplied, price scale
    profiles: dict | None = None          # contract -> date -> (first row, volume by price, total); not saved
    cash: dict | None = None              # contract -> date -> (high, low, close); not saved


def levels_for(profiles: dict, cash: dict, code: str, day: dt.date) -> dict[str, float]:
    """Log prices of the levels fixed before `day`, from earlier sessions in contract `code`.

    Levels that cannot be formed (no prior cash session, or fewer than five
    completed sessions in this contract) are NaN.
    """
    out = {k: np.nan for k in LEVEL_NAMES}
    before_cash = sorted(x for x in cash.get(code, {}) if x < day)
    if before_cash:
        hi, lo, cl = cash[code][before_cash[-1]]
        out["Prior cash high"], out["Prior cash low"], out["Prior cash close"] = (float(x) for x in np.log([hi, lo, cl]))
    before = sorted(x for x in profiles.get(code, {}) if x < day)[-PROFILE_SESSIONS:]
    if len(before) == PROFILE_SESSIONS:
        lo_row = min(profiles[code][x][0] for x in before)
        hi_row = max(profiles[code][x][0] + len(profiles[code][x][1]) for x in before)
        tot = np.zeros(hi_row - lo_row)
        for x in before:
            r0, counts, _ = profiles[code][x]
            tot[r0 - lo_row : r0 - lo_row + len(counts)] += counts
        poc, vah, val = value_area(lo_row, tot)
        out["5-day POC"], out["5-day VAH"], out["5-day VAL"] = (float(x) for x in np.log([poc, vah, val]))
    return out


LEVEL_NAMES = ["Prior cash high", "Prior cash low", "Prior cash close", "5-day POC", "5-day VAH", "5-day VAL"]


def build(paths: list[str | Path], log=print) -> RealSessions:
    """Read every file, then keep for each date the session from the file with the most volume."""
    best: dict[dt.date, DaySession] = {}
    skipped: dict[dt.date, str] = {}
    profiles: dict[str, dict] = {}   # contract -> date -> (first row, counts, total volume)
    cash: dict[str, dict] = {}       # contract -> date -> (high, low, close)
    for p in paths:
        bars = read_minute_bars(p)
        if bars is None:
            log(f"  {Path(p).name}: not a usable .scid file, skipped")
            continue
        got, skip = sessions_from_bars(bars)
        log(f"  {bars.name}: {len(bars.minute):,} traded minutes, {len(got)} sessions, price scale 1/{bars.scale:g}")
        for s in got:
            if s.day not in best or s.volume > best[s.day].volume:
                best[s.day] = s
        for day, why in skip:
            skipped.setdefault(day, why)
        code = contract_code(bars.name)
        for day, (r0, counts) in bars.profiles.items():
            total = float(counts.sum())
            held = profiles.setdefault(code, {}).get(day)
            if held is None or total > held[2]:
                profiles[code][day] = (r0, counts, total)
                if day in bars.cash:
                    cash.setdefault(code, {})[day] = bars.cash[day]
    days = sorted(best)
    used: dict[str, int] = {}
    for d in days:
        used[best[d].source] = used.get(best[d].source, 0) + 1
    # Levels fixed by the open, from sessions before today in the same contract, so that
    # prices are never mixed across a roll.
    lv = {k: np.full(len(days), np.nan) for k in LEVEL_NAMES}
    for i, d in enumerate(days):
        for k, x in levels_for(profiles, cash, contract_code(best[d].source), d).items():
            lv[k][i] = x
    logp = np.log(np.array([np.concatenate([[best[d].open], best[d].close]) for d in days]))
    sess = Sessions(
        logp=logp,
        on_high=np.log(np.array([best[d].on_high for d in days])),
        on_low=np.log(np.array([best[d].on_low for d in days])),
        high=np.log(np.array([best[d].high for d in days])),
        low=np.log(np.array([best[d].low for d in days])),
        levels=lv,
    )
    return RealSessions(sess, days, [best[d].source for d in days],
                        sorted((d, w) for d, w in skipped.items() if d not in best),
                        sorted((k, v, 0.0) for k, v in used.items()), profiles, cash)


def save(real: RealSessions, path: str | Path) -> None:
    s = real.sessions
    np.savez_compressed(path, logp=s.logp, on_high=s.on_high, on_low=s.on_low, high=s.high, low=s.low,
                        days=np.array([d.isoformat() for d in real.days]), sources=np.array(real.sources),
                        **{"level::" + k: a for k, a in (s.levels or {}).items()})


def load(path: str | Path) -> RealSessions:
    z = np.load(path, allow_pickle=False)
    lv = {k.split("::", 1)[1]: z[k] for k in z.files if k.startswith("level::")}
    sess = Sessions(z["logp"], z["on_high"], z["on_low"], high=z["high"], low=z["low"], levels=lv or None)
    return RealSessions(sess, [dt.date.fromisoformat(d) for d in z["days"]], list(z["sources"]), [], [])
