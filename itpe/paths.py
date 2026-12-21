"""Volatility scale, intraday profile, and normalized session paths.

Everything here uses only information available before the session it is
applied to, except `fit_profile` and `fit_vol_error`, which are fit on a
training span and then frozen.
"""

from dataclasses import dataclass

import numpy as np

from . import config as C


def realized_vol(sessions) -> np.ndarray:
    """Session realized volatility: root of summed squared 1-minute log returns."""
    return np.sqrt((sessions.minute_returns() ** 2).sum(axis=1))


def vol_forecast(rv: np.ndarray, halflife: float = 10.0, warmup: int = 20) -> np.ndarray:
    """V for each session from prior sessions only (EWMA of log realized vol).

    Entries before `warmup` sessions of history are NaN.
    """
    alpha = 1 - 0.5 ** (1 / halflife)
    out = np.full(rv.shape, np.nan)
    ew = np.log(rv[0])
    for d in range(1, len(rv)):
        if d >= warmup:
            out[d] = np.exp(ew)
        ew = (1 - alpha) * ew + alpha * np.log(rv[d])
    return out


def vol_forecast_next(rv: np.ndarray, halflife: float = 10.0) -> float:
    """The forecast V for the session after the last one in `rv` (same rule as `vol_forecast`)."""
    alpha = 1 - 0.5 ** (1 / halflife)
    ew = np.log(rv[0])
    for x in rv[1:]:
        ew = (1 - alpha) * ew + alpha * np.log(x)
    return float(np.exp(ew))


def fit_profile(sessions, smooth: int = 5) -> np.ndarray:
    """Variance weight by minute, summing to 1, from a training span."""
    r = sessions.minute_returns()
    share = (r**2) / (r**2).sum(axis=1, keepdims=True)
    w = share.mean(axis=0)
    if smooth > 1:
        k = np.ones(smooth) / smooth
        w = np.convolve(np.pad(w, smooth // 2, mode="edge"), k, mode="valid")
    return w / w.sum()


@dataclass
class VolError:
    """Distribution of log(realized vol / forecast V) on the training span."""

    mean: float
    sd: float


def fit_vol_error(rv: np.ndarray, v: np.ndarray) -> VolError:
    ok = ~np.isnan(v)
    e = np.log(rv[ok] / v[ok])
    return VolError(float(e.mean()), float(e.std(ddof=1)))


def vol_multiplier_posterior(
    minute_returns_so_far: np.ndarray, v: float, w: np.ndarray, err: VolError
) -> tuple[float, float]:
    """In-session volatility update (spec Section 6).

    Returns (mean, sd) of the log multiplier on V. Before the open this is the
    training error distribution. As minutes accrue, the observed ratio of
    realized to expected volatility pulls it, weakly at first.
    """
    n = len(minute_returns_so_far)
    if n == 0:
        return err.mean, err.sd
    realized = np.sqrt((minute_returns_so_far**2).sum())
    expected = v * np.sqrt(w[:n].sum())
    obs = np.log(max(realized, 1e-12) / expected)
    obs_var = 1.0 / (2.0 * n)
    prec = 1 / err.sd**2 + 1 / obs_var
    mean = (err.mean / err.sd**2 + obs / obs_var) / prec
    return float(mean), float(np.sqrt(1 / prec))


def session_paths(sessions, v: np.ndarray) -> np.ndarray:
    """Normalized paths x(b), b = 0..BUCKETS, in units of V. NaN rows where V is NaN."""
    closes = sessions.logp[:, :: C.BUCKET_MINUTES]
    return (closes - closes[:, :1]) / v[:, None]


def vol_multiplier_posterior_many(minute_returns: np.ndarray, minute: int, v: np.ndarray, w: np.ndarray, err: VolError):
    """`vol_multiplier_posterior` for many sessions at one minute. Returns (means, sds)."""
    n = minute_returns.shape[0]
    if minute == 0:
        return np.full(n, err.mean), np.full(n, err.sd)
    realized = np.sqrt((minute_returns[:, :minute] ** 2).sum(axis=1))
    obs = np.log(np.maximum(realized, 1e-12) / (v * np.sqrt(w[:minute].sum())))
    obs_var = 1.0 / (2.0 * minute)
    prec = 1 / err.sd**2 + 1 / obs_var
    return (err.mean / err.sd**2 + obs / obs_var) / prec, np.full(n, np.sqrt(1 / prec))


def k2(rv: np.ndarray, v: np.ndarray) -> float:
    """Training mean of (realized volatility / forecast V) squared."""
    ok = ~np.isnan(v)
    return float(((rv[ok] / v[ok]) ** 2).mean())


@dataclass
class OvernightVol:
    """Volatility forecast error explained by the overnight range (spec 16.3, weakness 1).

    log(realized vol / V) = a + b * log(overnight range / V) + noise. A narrow
    overnight range tends to precede a quiet session, which the trailing
    forecast V cannot know.
    """

    a: float
    b: float
    sd: float

    def errors(self, sessions, v: np.ndarray) -> list[VolError]:
        x = np.log((sessions.on_high - sessions.on_low) / v)
        return [VolError(float(self.a + self.b * xi), self.sd) for xi in x]


def fit_overnight_vol(sessions, rv: np.ndarray, v: np.ndarray) -> OvernightVol:
    ok = ~np.isnan(v) & (sessions.on_high > sessions.on_low)
    x = np.log((sessions.on_high[ok] - sessions.on_low[ok]) / v[ok])
    y = np.log(rv[ok] / v[ok])
    b, a = np.polyfit(x, y, 1)
    return OvernightVol(float(a), float(b), float((y - (a + b * x)).std(ddof=2)))
