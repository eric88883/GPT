"""Empirical baseline: the fat-tail fix (spec 16.7, finding 2).

The Gaussian baseline has the right spread and the wrong shape. Real
15-minute moves are fat-tailed, volatility comes in bursts, and how a session's
activity is spread through the day varies from one session to the next. This
module replaces the bell curve with history itself.

To forecast the rest of today from minute m, take what every past session did
from minute m to its close, rescale each one to today's volatility, and use
each in both directions. The result is a set of remaining paths that carries
the real distribution of moves: its tails, its bursts, its jumps. Using each
path in both directions keeps the baseline free of any directional view, so
the expected remaining path is exactly flat.

Rescaling has two parts. The slow part is the ratio of the two sessions'
volatility forecasts V. The fast part compares how active each session had
been up to minute m, relative to its own V, and carries a fraction of that
difference forward. The fraction is fitted on history at each update time,
because a hot morning does not imply an equally hot afternoon. Before 06:45
there is no intraday reading, and the overnight range is used the same way.

This is the "historical trajectory matching" of the original brief, applied to
volatility and not to direction.
"""

from dataclasses import dataclass

import numpy as np

from . import config as C
from . import null, shape


def _slope(x: np.ndarray, y: np.ndarray, lo: float, hi: float) -> float:
    x, y = x - x.mean(), y - y.mean()
    den = float((x * x).sum())
    return float(np.clip((x * y).sum() / den, lo, hi)) if den > 0 else 0.0


@dataclass
class Pool:
    r: np.ndarray        # (n, MINUTES) one-minute log returns
    hrel: np.ndarray     # (n, MINUTES) minute high minus the previous close
    lrel: np.ndarray     # (n, MINUTES) minute low minus the previous close
    rb: np.ndarray       # (n, BUCKETS) 15-minute log returns
    v: np.ndarray        # (n,) volatility forecast of each session
    csq: np.ndarray      # (n, MINUTES + 1) cumulative squared minute returns
    cw: np.ndarray       # (MINUTES + 1,) cumulative volatility profile
    on_x: np.ndarray     # (n,) log(overnight range / V)
    beta: np.ndarray     # (BUCKETS,) share of an intraday activity gap carried forward, by update time
    beta_on: float       # same for the overnight range, used before the first update

    @property
    def n(self) -> int:
        return self.r.shape[0]

    def activity(self, minute: int) -> np.ndarray:
        """log(realized volatility so far / expected so far) for every pool session."""
        return 0.5 * np.log(np.maximum(self.csq[:, minute], 1e-18)) - np.log(self.v) - 0.5 * np.log(self.cw[minute])

    def log_scale(self, minute: int, v: float, so_far: np.ndarray, on_range: float) -> np.ndarray:
        """Log of the factor that rescales each pool session's remainder to today."""
        out = np.log(v / self.v)
        b = minute // C.BUCKET_MINUTES
        if b == 0 or minute == 0:
            return out + self.beta_on * (np.log(on_range / v) - self.on_x)
        today = 0.5 * np.log(max(float((so_far**2).sum()), 1e-18)) - np.log(v) - 0.5 * np.log(self.cw[minute])
        return out + self.beta[b] * (today - self.activity(minute))

    def remaining(self, minute: int, v: float, so_far: np.ndarray, on_range: float):
        """Remaining one-minute paths from `minute`: closes, highs, lows.

        Each is (2n, remaining): every pool session as it happened and mirrored.
        Values are cumulative log returns from the current price.
        """
        sc = np.exp(self.log_scale(minute, v, so_far, on_range))[:, None]
        step = self.r[:, minute:] * sc
        cum = np.cumsum(step, axis=1)
        prev = cum - step
        hi, lo = prev + self.hrel[:, minute:] * sc, prev + self.lrel[:, minute:] * sc
        return np.concatenate([cum, -cum]), np.concatenate([hi, -lo]), np.concatenate([lo, -hi])

    def remaining_buckets(self, b: int, v: float, so_far: np.ndarray, on_range: float) -> np.ndarray:
        """Remaining 15-minute returns from bucket close `b`, shape (2n, remaining)."""
        sc = np.exp(self.log_scale(b * C.BUCKET_MINUTES, v, so_far, on_range))[:, None]
        step = self.rb[:, b:] * sc
        return np.concatenate([step, -step])


def fit(sessions, v: np.ndarray, w: np.ndarray, max_sessions: int | None = None) -> Pool:
    """Build the pool from a training span. `max_sessions` keeps only the most recent ones."""
    ok = ~np.isnan(v) & (sessions.on_high > sessions.on_low)
    idx = np.flatnonzero(ok)
    if max_sessions is not None:
        idx = idx[-max_sessions:]
    logp, vv = sessions.logp[idx], v[idx]
    r = np.diff(logp, axis=1)
    hi_s, lo_s = sessions.extremes()
    hrel = np.maximum(hi_s[idx][:, 1:] - logp[:, :-1], np.maximum(r, 0.0))
    lrel = np.minimum(lo_s[idx][:, 1:] - logp[:, :-1], np.minimum(r, 0.0))
    csq = np.concatenate([np.zeros((len(idx), 1)), np.cumsum(r**2, axis=1)], axis=1)
    cw = np.concatenate([[0.0], np.cumsum(w)])
    pool = Pool(r, hrel, lrel, np.diff(logp[:, :: C.BUCKET_MINUTES], axis=1), vv, csq, cw,
                np.log((sessions.on_high[idx] - sessions.on_low[idx]) / vv), np.zeros(C.BUCKETS), 0.0)
    total = csq[:, -1]
    pool.beta_on = _slope(pool.on_x, 0.5 * np.log(total) - np.log(vv), 0.0, 1.0)
    for b in range(1, C.BUCKETS):
        m = b * C.BUCKET_MINUTES
        rest = 0.5 * np.log(np.maximum(total - csq[:, m], 1e-18)) - np.log(vv) - 0.5 * np.log(1 - cw[m])
        rest = np.clip(rest, np.median(rest) - 3, np.median(rest) + 3)
        pool.beta[b] = _slope(pool.activity(m), rest, 0.0, 1.5)
    return pool


def _on_range(sessions, d: int) -> float:
    return float(sessions.on_high[d] - sessions.on_low[d])


def update(pool: Pool, basis: np.ndarray, logp_so_far: np.ndarray, v: float, w: np.ndarray, on_range: float) -> shape.Update:
    """The 15-minute update from the empirical baseline. Same outputs as `shape.update`."""
    minute = len(logp_so_far) - 1
    b = minute // C.BUCKET_MINUTES
    so_far = np.diff(logp_so_far)
    cum = np.cumsum(pool.remaining_buckets(b, v, so_far, on_range), axis=1)
    done = logp_so_far[-1] - logp_so_far[0]
    wb = np.sqrt(shape.bucket_weights(w))
    observed = np.diff(logp_so_far[:: C.BUCKET_MINUTES])
    if len(basis):
        std_obs = observed / (v * wb[:b])
        steps = np.diff(cum, axis=1, prepend=0.0) / (v * wb[b:])
        full = np.concatenate([np.broadcast_to(std_obs, (cum.shape[0], b)), steps], axis=1)
        scores = np.cumsum(full, axis=1) @ basis.T
        so = np.concatenate([np.cumsum(std_obs), np.full(C.BUCKETS - b, std_obs.sum())]) @ basis.T
        s_mean, s_sd = scores.mean(axis=0), scores.std(axis=0)
    else:
        s_mean = s_sd = so = np.zeros(0)
    typical_range = 1.596 * v * float(np.exp(np.median(pool.activity(C.MINUTES))))
    return shape.Update(
        bucket=b, expected_path=cum.mean(axis=0),
        band50=np.percentile(cum, [25, 75], axis=0), band90=np.percentile(cum, [5, 95], axis=0),
        p_close_above_now=float((cum[:, -1] > 0).mean() + 0.5 * (cum[:, -1] == 0).mean()),
        p_close_above_open=float((cum[:, -1] + done > 0).mean()),
        range_used=float((logp_so_far.max() - logp_so_far.min()) / typical_range),
        clock_used=float(w[:minute].sum()), score_mean=s_mean, score_sd=s_sd, score_so_far=so,
    )


@dataclass
class Coverage:
    cover50: np.ndarray   # (sessions, BUCKETS): share of remaining bucket ends inside the band
    cover90: np.ndarray
    crps: np.ndarray      # (sessions, BUCKETS): path CRPS, comparable with scoring.Scores.crps_null


def evaluate(pool: Pool, sessions, v: np.ndarray) -> Coverage:
    """Band coverage and path score of the empirical baseline on unseen sessions."""
    from .scoring import _crps
    ok = np.flatnonzero(~np.isnan(v))
    out = [np.zeros((len(ok), C.BUCKETS)) for _ in range(3)]
    r = sessions.minute_returns()
    rb = sessions.bucket_returns()
    for i, d in enumerate(ok):
        on = _on_range(sessions, d)
        for b in range(C.BUCKETS):
            cum = np.cumsum(pool.remaining_buckets(b, v[d], r[d, : b * C.BUCKET_MINUTES], on), axis=1)
            actual = np.cumsum(rb[d, b:])
            pit = ((cum < actual).sum(axis=0) + 0.5) / cum.shape[0]
            out[0][i, b] = ((pit >= 0.25) & (pit < 0.75)).mean()
            out[1][i, b] = ((pit >= 0.05) & (pit < 0.95)).mean()
            out[2][i, b] = _crps(cum[None], actual[None]).mean()
    return Coverage(*out)


def collect(pool: Pool, sessions, v: np.ndarray, refresh_minutes=(0, 60, 180, 300, 390), window: int | None = None,
            all_levels: bool = False, with_names: bool = False):
    """Target-odds calibration cases from the empirical baseline (compare calibration.collect).

    By default the overnight high and low. With `all_levels`, every level the
    sessions carry. A level counts as already touched once the session's range
    so far contains it; such cases are left out. `with_names` also returns the
    level name of each case.
    """
    preds, outs, names, used = [], [], [], 0
    r = sessions.minute_returns()
    hi_s, lo_s = sessions.extremes()
    levels = sessions.all_levels() if all_levels else {"Overnight high": sessions.on_high, "Overnight low": sessions.on_low}
    for d in range(sessions.n):
        if np.isnan(v[d]):
            continue
        used += 1
        p, on = sessions.logp[d], _on_range(sessions, d)
        for m in refresh_minutes:
            end = C.MINUTES if window is None else min(C.MINUTES, m + window)
            if end <= m:
                continue
            top, bottom = hi_s[d, : m + 1].max(), lo_s[d, : m + 1].min()
            open_levels = [(k, a[d]) for k, a in levels.items() if np.isfinite(a[d]) and not (bottom <= a[d] <= top)]
            if not open_levels:
                continue
            _, hi, lo = pool.remaining(m, v[d], r[d, :m], on)
            n = end - m
            reach_up, reach_dn = hi[:, :n].max(axis=1), lo[:, :n].min(axis=1)
            fut_hi, fut_lo = hi_s[d, m + 1 : end + 1].max(), lo_s[d, m + 1 : end + 1].min()
            for name, level in open_levels:
                if level > top:
                    preds.append(float((reach_up >= level - p[m]).mean()))
                    outs.append(fut_hi >= level)
                else:
                    preds.append(float((reach_dn <= level - p[m]).mean()))
                    outs.append(fut_lo <= level)
                names.append(name)
    out = (np.array(preds), np.array(outs, dtype=float), used)
    return out + (np.array(names),) if with_names else out


def target_table(pool: Pool, logp_so_far: np.ndarray, v: float, on_range: float, levels: dict[str, float]) -> null.TargetTable:
    minute = len(logp_so_far) - 1
    cum, hi, lo = pool.remaining(minute, v, np.diff(logp_so_far), on_range)
    return null.target_table(cum, minute, levels, highs=hi, lows=lo)


ROLL_WINDOW = 200   # sessions in the pool for live use: the most recent ones
ROLL_STEP = 20      # how often the pool is rebuilt when scoring history


def rolling(sessions, v: np.ndarray, fit_profile, start: int, fn, window: int = ROLL_WINDOW, step: int = ROLL_STEP):
    """Score sessions from `start` on with a pool of the `window` sessions before each block.

    This is how the baseline is used live: the pool is always recent history.
    `fn(pool, block_sessions, block_v)` does the scoring; results are returned per block.
    """
    out = []
    for a in range(start, sessions.n, step):
        b = min(a + step, sessions.n)
        lo = max(0, a - window)
        past = sessions.slice(lo, a)
        pool = fit(past, v[lo:a], fit_profile(past))
        out.append(fn(pool, sessions.slice(a, b), v[a:b]))
    return out


def evaluate_rolling(sessions, v, fit_profile, start: int, **kw) -> Coverage:
    parts = rolling(sessions, v, fit_profile, start, evaluate, **kw)
    return Coverage(*(np.concatenate([getattr(p, k) for p in parts]) for k in ("cover50", "cover90", "crps")))


def collect_rolling(sessions, v, fit_profile, start: int, window_minutes: int | None = None, all_levels: bool = False, **kw):
    """Rolling-pool calibration cases. With `all_levels` a fourth array gives each case's level name."""
    parts = rolling(sessions, v, fit_profile, start,
                    lambda pool, s, vv: collect(pool, s, vv, window=window_minutes, all_levels=all_levels, with_names=all_levels), **kw)
    out = (np.concatenate([p[0] for p in parts]), np.concatenate([p[1] for p in parts]), sum(p[2] for p in parts))
    return out + (np.concatenate([p[3] for p in parts]),) if all_levels else out
