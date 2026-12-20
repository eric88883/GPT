"""Tier A band coverage and Tier B skill for the updater (spec Section 7).

The shape model and the random-walk baseline are scored on the same sessions
with the same random draws, at every bucket close. Skill is the baseline's
score minus the model's, as a share of the baseline's; positive means the
model beat the random walk. Intervals come from resampling sessions.
"""

from dataclasses import dataclass

import numpy as np

from . import config as C
from . import paths, shape


def _crps(draws: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Sample CRPS. draws (n, sims, h), y (n, h) -> (n, h)."""
    m = draws.shape[1]
    s = np.sort(draws, axis=1)
    coef = (2 * np.arange(1, m + 1) - m - 1) / m**2
    spread = np.einsum("nsh,s->nh", s, coef)
    return np.abs(draws - y[:, None, :]).mean(axis=1) - spread


@dataclass
class Scores:
    """Per-session, per-bucket scores. Columns are bucket closes 0..BUCKETS-1."""

    crps_model: np.ndarray   # remaining-path CRPS, averaged over remaining bucket ends
    crps_null: np.ndarray
    brier_model: np.ndarray  # "closes above current price"
    brier_null: np.ndarray
    cover50: np.ndarray      # share of remaining bucket ends inside the model's 50% band
    cover90: np.ndarray

    @property
    def n(self) -> int:
        return self.crps_model.shape[0]


def evaluate(sessions, v, w, err, model: shape.ShapeModel, n_sims: int = 199, seed: int = 0) -> Scores:
    if (n_sims + 1) % 20:
        raise ValueError("n_sims + 1 must be divisible by 20 for exact band coverage")
    ok = ~np.isnan(v)
    logp, v = sessions.logp[ok], v[ok]
    n = len(v)
    rng = np.random.default_rng(seed)
    minute_r = np.diff(logp, axis=1)
    bucket_r = np.diff(logp[:, :: C.BUCKET_MINUTES], axis=1)
    null = shape.null_model()
    out = {k: np.zeros((n, C.BUCKETS)) for k in ("cm", "cn", "bm", "bn", "c50", "c90")}
    for b in range(C.BUCKETS):
        rem = C.BUCKETS - b
        minute = b * C.BUCKET_MINUTES
        mult = paths.vol_multiplier_posterior_many(minute_r, minute, v, w, err)
        k = np.exp(mult[0][:, None] + mult[1][:, None] * rng.normal(size=(n, n_sims)))
        z = rng.normal(size=(n, n_sims, rem))
        actual = np.cumsum(bucket_r[:, b:], axis=1)
        up = (actual[:, -1] > 0).astype(float)
        for tag, mdl in (("m", model), ("n", null)):
            draws = np.cumsum(shape.simulate_buckets(mdl, bucket_r[:, :b], v, w, mult, n_sims, rng, z=z, k=k), axis=2)
            out["c" + tag][:, b] = _crps(draws, actual).mean(axis=1)
            p = (draws[:, :, -1] > 0).mean(axis=1)
            out["b" + tag][:, b] = (p - up) ** 2
            if tag == "m":
                # Coverage by rank of the outcome among the draws. With n_sims + 1
                # divisible by 20 this is exact under calibration; reading bands off
                # sample percentiles would understate coverage by about a point.
                rank = (draws < actual[:, None, :]).sum(axis=1)
                m1 = n_sims + 1
                out["c50"][:, b] = ((rank >= 0.25 * m1) & (rank < 0.75 * m1)).mean(axis=1)
                out["c90"][:, b] = ((rank >= 0.05 * m1) & (rank < 0.95 * m1)).mean(axis=1)
    return Scores(out["cm"], out["cn"], out["bm"], out["bn"], out["c50"], out["c90"])


@dataclass
class Skill:
    skill: np.ndarray  # per bucket
    lo: np.ndarray     # 95% interval
    hi: np.ndarray

    @property
    def significant(self) -> np.ndarray:
        return self.lo > 0


def skill(model_score: np.ndarray, null_score: np.ndarray, n_boot: int = 1000, seed: int = 0) -> Skill:
    rng = np.random.default_rng(seed)
    n = model_score.shape[0]
    diff = null_score - model_score
    point = diff.mean(axis=0) / null_score.mean(axis=0)
    idx = rng.integers(0, n, size=(n_boot, n))
    boot = diff[idx].mean(axis=1) / null_score[idx].mean(axis=1)
    return Skill(point, np.percentile(boot, 2.5, axis=0), np.percentile(boot, 97.5, axis=0))


@dataclass
class TierB:
    passed: bool
    crps: Skill
    brier: Skill
    passing_buckets: list[int]
    years_positive: int
    years: int


def tier_b(scores: Scores, sessions_per_year: int = 250, first_bucket: int = 2) -> TierB:
    """Spec Section 7: skill with an interval excluding zero at two or more adjacent
    buckets from 07:00 Pacific on, holding in a majority of out-of-sample years."""
    c = skill(scores.crps_model, scores.crps_null)
    br = skill(scores.brier_model, scores.brier_null, seed=1)
    sig = c.significant & (np.arange(C.BUCKETS) >= first_bucket)
    adjacent = sig & (np.roll(sig, 1) | np.roll(sig, -1))
    adjacent[0] &= sig[1]
    adjacent[-1] &= sig[-2]
    buckets = [int(i) for i in np.flatnonzero(adjacent)]
    years = scores.n // sessions_per_year
    pos = 0
    if buckets:
        for y in range(years):
            s = slice(y * sessions_per_year, (y + 1) * sessions_per_year)
            d = (scores.crps_null[s][:, buckets] - scores.crps_model[s][:, buckets]).mean()
            pos += d > 0
    passed = bool(buckets) and years > 0 and pos > years / 2
    return TierB(passed, c, br, buckets, int(pos), years)
