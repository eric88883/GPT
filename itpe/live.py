"""Live mode: keep the session view current from Sierra Chart's files during the session.

Read-only toward Sierra: tick files are opened read-only and nothing is ever
written outside this project's own folder. No orders are read, sent, or
changed.

At start the whole tick history is read once to build past sessions (for the
volatility forecast, the pool of the most recent 200 sessions, the session
shapes, and the levels fixed before today). After that only the part of the
front contract's file since the overnight open is read, each cycle.

The forecast side is the empirical baseline of `itpe.empirical`: no
directional view. On NQ no usable directional structure was found, so the
direction tile always reads "No edge" in live mode.
"""

import datetime as dt
import json
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import config as C, empirical, paths, shape, sierra

LEAN = dict(decision="no edge", p=0.5, se=0.0,
            reason="direction is not forecast: no usable structure was found on NQ")


def pacific_now() -> dt.datetime:
    """Current Pacific wall-clock time, from the UTC clock and the US daylight rule."""
    utc = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    guess = utc - dt.timedelta(hours=8)
    return utc + dt.timedelta(hours=sierra.pacific_utc_offset_hours(guess.date()))


def trading_day(now_pt: dt.datetime) -> dt.date:
    """The session a moment belongs to: from 15:00 the evening session is the next day's."""
    day = now_pt.date() + dt.timedelta(days=1 if now_pt.time() >= dt.time(15, 0) else 0)
    while day.weekday() >= 5:
        day += dt.timedelta(days=1)
    return day


def nq_files(data_dir: Path) -> list[Path]:
    return sorted(p for p in Path(data_dir).glob("NQ*.scid")
                  if re.match(r"^NQ[HMUZ]\d{1,2}[-_.]", p.name) and "OPT" not in p.name)


@dataclass
class History:
    """Everything fixed before today's session."""

    day: dt.date
    n_sessions: int
    last_day: dt.date
    v: float                 # today's volatility forecast
    w: np.ndarray            # intraday volatility profile
    pool: empirical.Pool
    basis: np.ndarray
    basis_share: np.ndarray
    profiles: dict
    cash: dict


def build_history(data_dir: Path, day: dt.date, log=print) -> History:
    real = sierra.build(nq_files(data_dir), log=log)
    keep = [i for i, d in enumerate(real.days) if d < day]
    s = real.sessions.slice(keep[0], keep[-1] + 1)
    rv = paths.realized_vol(s)
    v_hist = paths.vol_forecast(rv)
    lo = max(0, s.n - empirical.ROLL_WINDOW)
    recent = s.slice(lo)
    w = paths.fit_profile(recent)
    pool = empirical.fit(recent, v_hist[lo:], w)
    basis, share = shape.descriptive_basis(shape.standardized_returns(s, v_hist, w))
    return History(day, s.n, real.days[keep[-1]], paths.vol_forecast_next(rv), w, pool, basis, share, real.profiles, real.cash)


@dataclass
class Today:
    source: str
    code: str
    open_minute: int         # minutes since the epoch, UTC, of 06:30 Pacific
    minute: int              # completed session minutes (0 before the first one completes)
    logp: np.ndarray         # (minute + 1,) the open, then each completed minute's close
    high: np.ndarray         # (minute + 1,) running-touch series, as Sessions.extremes()
    low: np.ndarray
    on_high: float           # log prices
    on_low: float
    last_tick: dt.datetime   # Pacific
    last_price: float


def read_today(data_dir: Path, day: dt.date, now_pt: dt.datetime) -> Today | None:
    """Today's overnight range and session so far, from the busiest contract file."""
    o = sierra.session_open_minute(day)
    off = sierra.pacific_utc_offset_hours(day)
    until = int(((now_pt - dt.timedelta(hours=off)) - sierra.EPOCH).total_seconds() * 1e6)
    best = None
    for path in nq_files(data_dir):
        if path.stat().st_mtime < (dt.datetime.now() - dt.timedelta(days=6)).timestamp() and until > (o + 10**6) * sierra.US_PER_MIN:
            continue
        bars = sierra.read_minute_bars(path, since_minute=o - C.OVERNIGHT_MINUTES, until_us=until)
        if bars is None:
            continue
        a = int(np.searchsorted(bars.minute, o))
        if a == 0:
            continue  # no overnight trades in this file
        vol = float(bars.volume.sum())
        if best is None or vol > best[0]:
            best = (vol, bars, a)
    if best is None:
        return None
    _, bars, a = best
    done = int(min(C.MINUTES, max(0, until // sierra.US_PER_MIN - o)))
    b = int(np.searchsorted(bars.minute, o + done))
    last_overnight = float(bars.close[a - 1])
    first_px = float(bars.open[a]) if b > a else last_overnight
    close = np.full(done, np.nan)
    high, low = close.copy(), close.copy()
    pos = (bars.minute[a:b] - o).astype(int)
    close[pos], high[pos], low[pos] = bars.close[a:b], bars.high[a:b], bars.low[a:b]
    prev = first_px
    for i in range(done):  # minutes without trades carry the last price forward
        if np.isnan(close[i]):
            close[i] = high[i] = low[i] = prev
        prev = close[i]
    last_us = int(bars.minute[-1]) * sierra.US_PER_MIN
    return Today(
        bars.name, sierra.contract_code(bars.name), o, done,
        np.log(np.concatenate([[first_px], close])),
        np.log(np.concatenate([[first_px], high])), np.log(np.concatenate([[first_px], low])),
        float(np.log(bars.high[:a].max())), float(np.log(bars.low[:a].min())),
        sierra.EPOCH + dt.timedelta(microseconds=last_us) + dt.timedelta(hours=off), float(bars.close[-1]),
    )


def _r(x, nd=1):
    return [round(float(v), nd) for v in np.asarray(x).ravel()]


def snapshot(h: History, t: Today, levels: dict[str, float], m: int) -> dict:
    """The page's data for one moment `m` (completed minutes) of today's session."""
    logp, now = t.logp[: m + 1], t.logp[m]
    on_range = t.on_high - t.on_low
    so_far = np.diff(logp)
    cum, hi, lo = h.pool.remaining(m, h.v, so_far, on_range)
    rem = C.MINUTES - m
    fut = [x for x in range(C.BUCKET_MINUTES, C.MINUTES + 1, C.BUCKET_MINUTES) if x > m]
    idx = [x - m - 1 for x in fut]
    at = cum[:, idx]

    # Position on the session shapes: the path at every bucket end, observed then forecast.
    wb = np.sqrt(shape.bucket_weights(h.w))
    ends = np.arange(C.BUCKET_MINUTES, C.MINUTES + 1, C.BUCKET_MINUTES)
    seen = ends[ends <= m]
    obs_path = logp[seen] - logp[0]
    flat = np.concatenate([obs_path, np.full(len(fut), now - logp[0])])
    full = np.concatenate([np.broadcast_to(obs_path, (cum.shape[0], len(seen))), (now - logp[0]) + at], axis=1)
    to_scores = lambda p: (np.cumsum(np.diff(p, prepend=0.0, axis=-1) / (h.v * wb), axis=-1)) @ h.basis.T
    scores = to_scores(full)

    top, bottom = t.high[: m + 1].max(), t.low[: m + 1].min()
    running_hi, running_lo = np.maximum.accumulate(t.high[: m + 1]), np.minimum.accumulate(t.low[: m + 1])
    rows, open_levels = [], {}
    reach_t = {}
    for name, lv in levels.items():
        if not np.isfinite(lv):
            continue
        price = round(float(np.exp(lv)), 2)
        if bottom <= lv <= top:
            when = int(np.argmax((running_hi >= lv) & (running_lo <= lv)))
            rows.append(dict(name=name, price=price, touched=C.minute_to_clock(when)))
            continue
        hit = hi >= lv - now if lv > top else lo <= lv - now
        any_hit = hit.any(axis=1)
        first = np.where(any_hit, hit.argmax(axis=1), rem)
        reach_t[name] = first
        open_levels[name] = lv - now
        p_close = float(any_hit.mean())
        within = lambda end: float((first < end - m).mean())
        rows.append(dict(
            name=name, price=price, touched=None,
            p60=round(within(min(m + 60, C.MINUTES)), 3),
            pcash=round(within(C.CASH_CLOSE_MINUTE), 3) if m < C.CASH_CLOSE_MINUTE else None,
            pclose=round(p_close, 3),
            arrival=C.minute_to_clock(int(np.median(first[any_hit])) + m + 1) if any_hit.any() else None,
            path=_r(np.exp(now + at[any_hit].mean(axis=0)), 1) if p_close >= 0.05 and fut else None,
        ))
    first_touch = None
    above = [(d, k) for k, d in open_levels.items() if d > 0]
    below = [(-d, k) for k, d in open_levels.items() if d < 0]
    if above and below:
        up, dn = min(above)[1], min(below)[1]
        tu, td = reach_t[up], reach_t[dn]
        first_touch = {up: round(float(((tu < td) & (tu < rem)).mean()), 3),
                       dn: round(float(((td < tu) & (td < rem)).mean()), 3),
                       "neither": round(float(((tu == rem) & (td == rem)).mean()), 3)}
    typical = 1.596 * h.v * float(np.exp(np.median(h.pool.activity(C.MINUTES))))
    return dict(
        minute=m, clock=C.minute_to_clock(m), fut=fut,
        expected=_r(np.exp(now + at.mean(axis=0))) if fut else [],
        b50=[_r(np.exp(now + np.percentile(at, 25, axis=0))), _r(np.exp(now + np.percentile(at, 75, axis=0)))] if fut else [[], []],
        b90=[_r(np.exp(now + np.percentile(at, 5, axis=0))), _r(np.exp(now + np.percentile(at, 95, axis=0)))] if fut else [[], []],
        p_now=0.5, p_open=round(float((cum[:, -1] + now - logp[0] > 0).mean()), 3) if rem else float(now > logp[0]),
        range_used=round(float((top - bottom) / typical), 2), clock_used=round(float(h.w[:m].sum()), 3),
        scores=dict(so_far=_r(to_scores(flat)), mean=_r(scores.mean(axis=0)), sd=_r(scores.std(axis=0))),
        targets=rows, first=first_touch, lean=LEAN,
        scale=_r(np.exp(h.pool.log_scale(m, h.v, so_far, on_range)), 4),
    )


def build_payload(h: History, t: Today, now_pt: dt.datetime, validation: dict | None, refresh_seconds: int) -> dict:
    levels = {"Overnight high": t.on_high, "Overnight low": t.on_low}
    levels.update(sierra.levels_for(h.profiles, h.cash, t.code, h.day))
    moments = sorted(set(range(0, min(t.minute, C.MINUTES - 1) + 1, C.BUCKET_MINUTES)) | ({t.minute} if t.minute < C.MINUTES else set()))
    snaps = [snapshot(h, t, levels, m) for m in moments]
    age = (now_pt - t.last_tick).total_seconds()
    closed = t.minute >= C.MINUTES
    status = ("Session closed at 14:00. " if closed else "") + f"Last trade {t.last_tick:%H:%M:%S} at {t.last_price:,.2f}."
    stale = (not closed) and age > 180
    if stale:
        status += f" No new trades for {int(age // 60)} minutes: check that Sierra Chart is connected."
    missing = [k for k in sierra.LEVEL_NAMES if not np.isfinite(levels.get(k, np.nan))]
    note = (f"{status} Contract file {t.source}. History: {h.n_sessions} sessions to {h.last_day}; "
            f"forecasts use the most recent {h.pool.n}. Page written {now_pt:%H:%M:%S} Pacific.")
    if missing:
        note += " Not available today (fewer than five sessions of this contract on file, or no prior cash session): " + ", ".join(missing) + "."
    case = dict(
        label="NQ live", note=note, banner="Live NQ data." if not stale else "Live NQ data: STALE.", kind="real NQ",
        day=str(h.day), block_name="blocks", path=_r(np.exp(t.logp[: t.minute + 1])), snaps=snaps,
        pool=[[int(x) for x in row] for row in np.round(h.pool.r * 1e6).astype(int)],
        shapes=[[round(float(x), 4) for x in bv] for bv in h.basis],
        shape_names=["Drift", "One bend", "Two bends", "Three bends"][: len(h.basis)],
        shape_share=[round(float(x), 3) for x in h.basis_share], validation=validation,
    )
    return dict(cases=[case], buckets=C.BUCKETS, bucket_minutes=C.BUCKET_MINUTES, minutes=C.MINUTES,
                cash_close=C.CASH_CLOSE_MINUTE, open_clock=C.SESSION_OPEN_PT, live=dict(refresh_seconds=refresh_seconds))


WAITING = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta http-equiv="refresh" content="{refresh}">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>ITPE live</title>
<style>body{{font:16px/1.5 system-ui,sans-serif;max-width:720px;margin:60px auto;padding:0 20px;color:#191919;background:#f5f5f3}}
@media (prefers-color-scheme: dark){{body{{color:#efefef;background:#111}}}} h1{{font-size:22px}} p{{margin:8px 0}}</style></head>
<body><h1>ITPE live: {title}</h1>{body}<p>Page written {when} Pacific. It refreshes by itself every {refresh} seconds.</p></body></html>"""


def waiting_page(title: str, lines: list[str], now_pt: dt.datetime, refresh_seconds: int) -> str:
    return WAITING.format(title=title, body="".join(f"<p>{x}</p>" for x in lines), when=f"{now_pt:%Y-%m-%d %H:%M:%S}", refresh=refresh_seconds)


def write_page(html: str, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    tmp.write_text(html, encoding="utf-8")
    tmp.replace(out)


def render(payload: dict) -> str:
    template = (Path(__file__).parent / "templates" / "session_view.html").read_text(encoding="utf-8")
    return template.replace("/*DATA*/null", json.dumps(payload, separators=(",", ":")))
