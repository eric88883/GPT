"""Tier A test for the target table: do stated touch probabilities come true?

For each out-of-sample session and each refresh minute, the baseline's
probability that an untouched overnight level is touched within a window is
recorded with the outcome. Reliability is then read by probability bin.
"""

from dataclasses import dataclass

import numpy as np

from . import config as C
from . import null, paths, shape


@dataclass
class Reliability:
    bin_lo: np.ndarray
    bin_hi: np.ndarray
    count: np.ndarray
    mean_pred: np.ndarray
    freq: np.ndarray
    brier: float
    n: int
    n_sessions: int

    def max_gap(self, min_count: int = 50) -> float:
        ok = self.count >= min_count
        return float(np.abs(self.mean_pred[ok] - self.freq[ok]).max())


def collect(
    sessions,
    v: np.ndarray,
    w: np.ndarray,
    err,
    refresh_minutes=(0, 60, 180, 300, 390),
    window: int | None = None,
    update_vol: bool = True,
) -> tuple[np.ndarray, np.ndarray, int]:
    """Predicted probabilities and outcomes. `window` in minutes; None means to the close.

    `err` is one VolError for every session, or a list with one per session
    (for example from OvernightVol.errors). Where the sessions carry one-minute
    highs and lows, touches are read from those and the formula is used without
    the once-per-minute correction.
    """
    preds, outs = [], []
    r = sessions.minute_returns()
    hi_series, lo_series = sessions.extremes()
    discrete = sessions.high is None
    used = 0
    for d in range(sessions.n):
        if np.isnan(v[d]):
            continue
        used += 1
        p = sessions.logp[d]
        e = err[d] if isinstance(err, list) else err
        for m in refresh_minutes:
            end = C.MINUTES if window is None else min(C.MINUTES, m + window)
            if end <= m:
                continue
            mult = paths.vol_multiplier_posterior(r[d, :m], v[d], w, e) if update_vol else (e.mean, e.sd)
            hi_so_far, lo_so_far = hi_series[d, : m + 1].max(), lo_series[d, : m + 1].min()
            for level, up in ((sessions.on_high[d], True), (sessions.on_low[d], False)):
                touched = hi_so_far >= level if up else lo_so_far <= level
                if touched:
                    continue
                preds.append(null.touch_prob_analytic(level - p[m], m, end, v[d], w, mult, discrete=discrete))
                outs.append(hi_series[d, m + 1 : end + 1].max() >= level if up else lo_series[d, m + 1 : end + 1].min() <= level)
    return np.array(preds), np.array(outs, dtype=float), used


def reliability(preds: np.ndarray, outs: np.ndarray, n_sessions: int, bins: int = 10) -> Reliability:
    edges = np.linspace(0, 1, bins + 1)
    idx = np.clip(np.digitize(preds, edges) - 1, 0, bins - 1)
    count = np.bincount(idx, minlength=bins)
    with np.errstate(invalid="ignore"):
        mp = np.bincount(idx, preds, bins) / count
        fr = np.bincount(idx, outs, bins) / count
    return Reliability(edges[:-1], edges[1:], count, mp, fr, float(((preds - outs) ** 2).mean()), len(preds), n_sessions)


def shape_target_skill(
    sessions, v, w, err, model, refresh_minutes=(60, 180, 300), n_sims: int = 300, seed: int = 0
) -> dict:
    """Spec Section 7, shape contribution to targets.

    Touch-by-close probabilities for the overnight high and low from the shape
    model against the same from the baseline, on the same sessions with the
    same random seed. Returns Brier scores and the skill of the shape model
    over the baseline (positive means the shape improved the target odds).
    """
    base = shape.null_model()
    pm, pn, out = [], [], []
    r = sessions.minute_returns()
    for d in range(sessions.n):
        if np.isnan(v[d]):
            continue
        p = sessions.logp[d]
        for m in refresh_minutes:
            levels = {}
            if p[: m + 1].max() < sessions.on_high[d]:
                levels["hi"] = sessions.on_high[d] - p[m]
            if p[: m + 1].min() > sessions.on_low[d]:
                levels["lo"] = sessions.on_low[d] - p[m]
            if not levels:
                continue
            mult = paths.vol_multiplier_posterior(r[d, :m], v[d], w, err)
            probs = []
            for mdl in (model, base):
                sims = shape.simulate_minutes(mdl, p[: m + 1], v[d], w, mult, n_sims, np.random.default_rng(seed + d * 1000 + m))
                probs.append({row.name: row.p_by_close for row in null.target_table(sims, m, levels).rows})
            future = p[m + 1 :]
            for name in levels:
                pm.append(probs[0][name])
                pn.append(probs[1][name])
                out.append(future.max() >= sessions.on_high[d] if name == "hi" else future.min() <= sessions.on_low[d])
    pm, pn, out = np.array(pm), np.array(pn), np.array(out, float)
    bm, bn = float(((pm - out) ** 2).mean()), float(((pn - out) ** 2).mean())
    diff = (pn - out) ** 2 - (pm - out) ** 2
    se = float(diff.std(ddof=1) / np.sqrt(len(diff)))
    return dict(n=len(out), brier_shape=bm, brier_baseline=bn, skill=1 - bm / bn, diff=float(diff.mean()), diff_se=se,
                preds=pm, preds_baseline=pn, outcomes=out)
