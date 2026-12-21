"""Random-walk baseline and the target table (spec Sections 6 to 8).

Two independent engines compute touch probabilities:
  - `touch_prob_analytic`: reflection principle for a time-changed Brownian
    motion, averaged over the volatility-multiplier distribution.
  - `simulate_remaining` + `target_table`: Monte Carlo at 1-minute steps.
They are cross-checked against each other in the tests. The Monte Carlo engine
also produces what the formula cannot: which target is touched first, arrival
times, and the expected path conditional on arrival.

Prices are log prices. A level's distance is level minus current price.
"""

from dataclasses import dataclass

import numpy as np
from scipy.stats import norm

from . import config as C

BGK = 0.5826  # discrete-monitoring shift (Broadie, Glasserman, Kou)
_GH_X, _GH_W = np.polynomial.hermite_e.hermegauss(21)
_GH_W = _GH_W / _GH_W.sum()


def touch_prob_analytic(
    distance: float,
    minute_now: int,
    minute_end: int,
    v: float,
    w: np.ndarray,
    mult: tuple[float, float],
    discrete: bool = True,
) -> float:
    """P(level at `distance` is touched in (minute_now, minute_end]).

    `discrete=True` corrects for touches being checked once per minute (use for
    1-minute closes). With 1-minute highs and lows, monitoring is effectively
    continuous and `discrete=False` applies.
    """
    n = minute_end - minute_now
    if n <= 0:
        return 0.0
    d = abs(distance)
    if d == 0:
        return 1.0
    var = v**2 * w[minute_now:minute_end].sum()
    k = np.exp(mult[0] + mult[1] * _GH_X)  # volatility multiplier nodes
    sd = k * np.sqrt(var)
    shift = BGK * sd / np.sqrt(n) if discrete else 0.0
    p = 2 * norm.sf((d + shift) / sd)
    return float((p * _GH_W).sum())


def simulate_remaining(
    n_sims: int,
    minute_now: int,
    v: float,
    w: np.ndarray,
    mult: tuple[float, float],
    rng: np.random.Generator,
) -> np.ndarray:
    """Cumulative log return paths from now to the close, shape (n_sims, remaining)."""
    k = np.exp(rng.normal(mult[0], mult[1], n_sims))[:, None]
    steps = rng.normal(0, 1, (n_sims, C.MINUTES - minute_now)) * np.sqrt(w[minute_now:]) * v * k
    return np.cumsum(steps, axis=1)


@dataclass
class TargetRow:
    name: str
    distance: float
    p_by_bucket: dict[int, float]   # bucket index (1-based end) -> P(touched by its end)
    p_by_close: float
    median_arrival_minute: float | None  # session minute, conditional on arrival
    path_if_reached: np.ndarray | None   # mean cumulative return at each remaining bucket end


@dataclass
class TargetTable:
    minute_now: int
    rows: list[TargetRow]
    first_touch: dict[str, float] | None  # nearest level above vs below: who is touched first


def target_table(
    paths: np.ndarray,
    minute_now: int,
    levels: dict[str, float],
    highs: np.ndarray | None = None,
    lows: np.ndarray | None = None,
) -> TargetTable:
    """Build the target table from remaining paths.

    `levels` maps a name to its distance from the current price (log units),
    untouched levels only. Where one-minute `highs` and `lows` of the same
    paths are given, touches are read from those; otherwise from the closes.
    """
    highs = paths if highs is None else highs
    lows = paths if lows is None else lows
    n_sims, rem = paths.shape
    bucket_ends = [m for m in range(C.BUCKET_MINUTES, C.MINUTES + 1, C.BUCKET_MINUTES) if m > minute_now]
    end_idx = [m - minute_now - 1 for m in bucket_ends]
    first = {}
    rows = []
    for name, dist in levels.items():
        hit = highs >= dist if dist > 0 else lows <= dist
        any_hit = hit.any(axis=1)
        t = np.where(any_hit, hit.argmax(axis=1), rem)  # index of first touch
        first[name] = t
        p_bucket = {m // C.BUCKET_MINUTES: float((t <= i).mean()) for m, i in zip(bucket_ends, end_idx)}
        if any_hit.any():
            med = float(np.median(t[any_hit])) + minute_now + 1
            cond = paths[any_hit][:, end_idx].mean(axis=0)
        else:
            med, cond = None, None
        rows.append(TargetRow(name, dist, p_bucket, float(any_hit.mean()), med, cond))

    ft = None
    above = [(d, n) for n, d in levels.items() if d > 0]
    below = [(-d, n) for n, d in levels.items() if d < 0]
    if above and below:
        up, dn = min(above)[1], min(below)[1]
        tu, td = first[up], first[dn]
        ft = {
            up: float(((tu < td) & (tu < rem)).mean()),
            dn: float(((td < tu) & (td < rem)).mean()),
            "neither": float(((tu == rem) & (td == rem)).mean()),
        }
    return TargetTable(minute_now, rows, ft)
