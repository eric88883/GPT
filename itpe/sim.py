"""Simulated sessions for testing the pipeline before real data exists.

The generator is a driftless random walk in log price with:
  - a persistent daily volatility level plus an unpredictable daily shock,
  - an intraday volatility profile (high at the open, quiet midday, a bump
    at the cash close, quiet after it),
  - an overnight segment that sets the overnight high and low.

Optional planted structure, so the diagnostics can be shown to detect
structure when it exists:
  - `momentum`: 15-minute returns follow the previous bucket's. A single value
    for every session, or one value per session to plant a burst.
  - `trend`: a slow hidden state, persistent across days, tilts each session's
    direction.
"""

from dataclasses import dataclass

import numpy as np

from . import config as C


@dataclass
class Sessions:
    """One row per session. Log prices throughout."""

    logp: np.ndarray        # (n, MINUTES + 1); column 0 is the session open
    on_high: np.ndarray     # (n,) overnight high
    on_low: np.ndarray      # (n,) overnight low
    true_vol: np.ndarray | None = None  # (n,) simulation truth, never used by models
    high: np.ndarray | None = None      # (n, MINUTES) one-minute highs, real data only
    low: np.ndarray | None = None       # (n, MINUTES) one-minute lows, real data only
    levels: dict | None = None          # name -> (n,) log price of further fixed levels; NaN where unknown

    def all_levels(self) -> dict:
        """Every level fixed by the open: the overnight high and low, then any others."""
        out = {"Overnight high": self.on_high, "Overnight low": self.on_low}
        out.update(self.levels or {})
        return out

    def extremes(self) -> tuple[np.ndarray, np.ndarray]:
        """Running-touch series, shape (n, MINUTES + 1): column 0 is the open.

        With real data these are the one-minute highs and lows, so a touch
        inside a minute is seen. Simulated sessions have closes only.
        """
        if self.high is None:
            return self.logp, self.logp
        o = self.logp[:, :1]
        return np.concatenate([o, self.high], axis=1), np.concatenate([o, self.low], axis=1)

    @property
    def n(self) -> int:
        return self.logp.shape[0]

    def minute_returns(self) -> np.ndarray:
        return np.diff(self.logp, axis=1)

    def bucket_returns(self) -> np.ndarray:
        closes = self.logp[:, :: C.BUCKET_MINUTES]
        return np.diff(closes, axis=1)

    def slice(self, start: int, stop: int | None = None) -> "Sessions":
        s = slice(start, stop)
        tv = None if self.true_vol is None else self.true_vol[s]
        hi = None if self.high is None else self.high[s]
        lo = None if self.low is None else self.low[s]
        lv = None if self.levels is None else {k: a[s] for k, a in self.levels.items()}
        return Sessions(self.logp[s], self.on_high[s], self.on_low[s], tv, hi, lo, lv)


def true_profile() -> np.ndarray:
    """Variance weights by minute, summing to 1."""
    m = np.arange(C.MINUTES)
    open_burst = 2.2 * np.exp(-m / 35.0)
    close_bump = 1.1 * np.exp(-0.5 * ((m - C.CASH_CLOSE_MINUTE) / 14.0) ** 2)
    base = np.where(m < C.CASH_CLOSE_MINUTE, 0.75, 0.22)
    w = base + open_burst + close_bump
    return w / w.sum()


def simulate(
    n_sessions: int,
    seed: int = 0,
    momentum=0.0,
    mean_vol: float = 0.012,
    trend: float = 0.0,
    start_price: float = 20000.0,
) -> Sessions:
    """Simulate sessions.

    `momentum` is the AR(1) coefficient on 15-minute returns (float, or an
    array with one value per session). `trend` scales a day-to-day persistent
    drift, in units of the session's volatility.
    """
    rng = np.random.default_rng(seed)
    w = true_profile()

    # Daily volatility: persistent component plus an unforecastable shock.
    phi, stat_sd, shock_sd = 0.95, 0.35, 0.20
    innov_sd = stat_sd * np.sqrt(1 - phi**2)
    lv = np.empty(n_sessions)
    x = rng.normal(0, stat_sd)
    for d in range(n_sessions):
        x = phi * x + rng.normal(0, innov_sd)
        lv[d] = x
    vol = mean_vol * np.exp(lv + rng.normal(0, shock_sd, n_sessions))

    momentum = np.broadcast_to(np.asarray(momentum, float), (n_sessions,))
    g = np.zeros(n_sessions)
    if trend:
        trng = np.random.default_rng(seed + 7919)  # separate stream: leaves the base path unchanged
        state = trng.normal()
        for d in range(n_sessions):
            state = 0.9 * state + trng.normal(0, np.sqrt(1 - 0.81))
            g[d] = state

    logp = np.empty((n_sessions, C.MINUTES + 1))
    on_high = np.empty(n_sessions)
    on_low = np.empty(n_sessions)
    prev_close = np.log(start_price)
    for d in range(n_sessions):
        on_steps = rng.normal(0, 0.6 * vol[d] / np.sqrt(C.OVERNIGHT_MINUTES), C.OVERNIGHT_MINUTES)
        on_path = prev_close + np.concatenate([[0.0], np.cumsum(on_steps)])
        on_high[d], on_low[d] = on_path.max(), on_path.min()
        r = rng.normal(0, 1, C.MINUTES) * vol[d] * np.sqrt(w)
        if trend:
            r = r + trend * vol[d] * g[d] * w
        if momentum[d]:
            rb = r.reshape(C.BUCKETS, C.BUCKET_MINUTES)
            for b in range(1, C.BUCKETS):
                carry = momentum[d] * rb[b - 1].sum()
                rb[b] += carry / C.BUCKET_MINUTES
            r = rb.reshape(-1)
        logp[d] = on_path[-1] + np.concatenate([[0.0], np.cumsum(r)])
        prev_close = logp[d, -1]
    return Sessions(logp, on_high, on_low, vol)
