"""Abstention rule (spec Section 6).

The default directional output is "no edge". A lean is shown only when both:
  (a) the forecast probability of closing above the current price differs
      from one half by more than `k` times its own standard error, and
  (b) that update time has passed Tier B in walk-forward scoring.

The standard error comes from refitting the model on resampled training
sessions: it measures how much the forecast would move with a different draw
of history of the same length.
"""

from dataclasses import dataclass

import numpy as np

from . import config as C
from . import paths, shape

NO_EDGE, UP, DOWN = "no edge", "up", "down"


@dataclass
class Lean:
    decision: str
    p: float          # P(close above current price)
    se: float         # standard error of p from resampled history
    reason: str


def lean(model, ensemble, observed, v, w, mult, passing_buckets, k: float = 2.0) -> Lean:
    """Decision for one session at the close of bucket len(observed)."""
    b = len(observed)
    p = float(shape.p_close_above_now(model, observed, v, w, mult)[0])
    if model.is_null:
        return Lean(NO_EDGE, p, 0.0, "the model is the random-walk baseline")
    se = float(np.std([shape.p_close_above_now(m, observed, v, w, mult)[0] for m in ensemble], ddof=1))
    if b not in passing_buckets:
        return Lean(NO_EDGE, p, se, "this update time has not passed Tier B")
    if abs(p - 0.5) <= k * se:
        return Lean(NO_EDGE, p, se, f"within {k:g} standard errors of even odds")
    return Lean(UP if p > 0.5 else DOWN, p, se, f"beyond {k:g} standard errors, at a Tier B update time")


@dataclass
class AbstentionReport:
    """Spec Section 7, abstention scoring."""

    share_shown: float        # of all session-by-update-time cases
    n_shown: int
    n_cases: int
    hit_rate: float           # share of shown leans where the close went the leaned way
    hit_rate_lo: float        # 95% interval, resampling sessions
    hit_rate_hi: float
    brier_shown: float        # Brier score of p on shown cases
    brier_even: float         # Brier score of 0.5 on the same cases
    shown_by_bucket: np.ndarray


def evaluate(sessions, v, w, err, model, ensemble, passing_buckets, k: float = 2.0, seed: int = 0) -> AbstentionReport:
    ok = ~np.isnan(v)
    logp, v = sessions.logp[ok], v[ok]
    n = len(v)
    minute_r = np.diff(logp, axis=1)
    bucket_r = np.diff(logp[:, :: C.BUCKET_MINUTES], axis=1)
    shown = np.zeros((n, C.BUCKETS), bool)
    hit = np.zeros((n, C.BUCKETS), bool)
    sq = np.zeros((n, C.BUCKETS))
    if not model.is_null:
        for b in passing_buckets:
            mult = paths.vol_multiplier_posterior_many(minute_r, b * C.BUCKET_MINUTES, v, w, err)
            p = shape.p_close_above_now(model, bucket_r[:, :b], v, w, mult)
            se = np.std([shape.p_close_above_now(m, bucket_r[:, :b], v, w, mult) for m in ensemble], axis=0, ddof=1)
            up = bucket_r[:, b:].sum(axis=1) > 0
            shown[:, b] = np.abs(p - 0.5) > k * se
            hit[:, b] = (p > 0.5) == up
            sq[:, b] = (p - up) ** 2
    n_shown = int(shown.sum())
    if n_shown == 0:
        return AbstentionReport(0.0, 0, n * C.BUCKETS, np.nan, np.nan, np.nan, np.nan, 0.25, shown.sum(axis=0))
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, n, size=(1000, n))
    hs, ss = (hit & shown).sum(axis=1), shown.sum(axis=1)
    boot = hs[idx].sum(axis=1) / np.maximum(ss[idx].sum(axis=1), 1)
    return AbstentionReport(
        n_shown / (n * C.BUCKETS), n_shown, n * C.BUCKETS,
        float(hit[shown].mean()), float(np.percentile(boot, 2.5)), float(np.percentile(boot, 97.5)),
        float(sq[shown].mean()), 0.25, shown.sum(axis=0),
    )
