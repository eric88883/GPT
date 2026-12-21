"""Session view: a self-contained HTML page for stepping through one session.

`build_case` runs the whole pipeline on one simulated history and packages one
out-of-sample session, with a snapshot at every 15-minute update, plus the
walk-forward validation results for that history. `write_html` embeds one or
more cases in the page template. The page has no external dependencies.

The same snapshot structure is what a live feed will fill once real data is
connected; only the data source changes.
"""

import json
from pathlib import Path

import numpy as np

from . import abstain, calibration, config as C, empirical, null, paths, scoring, shape, sim, wavelet

TEMPLATE = Path(__file__).parent / "templates" / "session_view.html"
DIAG_TEMPLATE = Path(__file__).parent / "templates" / "diagnostics.html"
SHAPE_NAMES = ["Drift", "One bend", "Two bends", "Three bends"]


def _pick_session(s, start: int) -> int:
    """An out-of-sample session where one overnight level is touched mid-session."""
    for d in range(start + 200, s.n):
        p = s.logp[d]
        hi_t = np.argmax(p >= s.on_high[d]) if (p >= s.on_high[d]).any() else -1
        lo_t = np.argmax(p <= s.on_low[d]) if (p <= s.on_low[d]).any() else -1
        if 150 <= hi_t <= 300 and lo_t == -1 and s.on_high[d] - p[0] > 0.002 and p[0] - s.on_low[d] > 0.002:
            return d
    return start + 200


def _r(x, nd=2):
    return [round(float(v), nd) for v in np.asarray(x).ravel()]


def build_case(label: str, note: str, seed: int, momentum: float, train: int = 1000, n: int = 3000) -> dict:
    """A case from simulated sessions."""
    return case_from_sessions(sim.simulate(n, seed=seed, momentum=momentum), label, note, train)


def case_from_sessions(
    s, label: str, note: str, train: int, banner: str = "Simulated data, not NQ.", kind: str = "simulated",
    session_index: int | None = None, day_label: str | None = None, block: int = 250, block_name: str = "simulated years",
) -> dict:
    """Run the pipeline on any sessions (simulated or real) and package one session for the page."""
    rv = paths.realized_vol(s)
    v = paths.vol_forecast(rv)
    w = paths.fit_profile(s.slice(0, train))
    err = paths.fit_vol_error(rv[:train], v[:train])
    u = shape.standardized_returns(s, v, w)
    k2 = paths.k2(rv[:train], v[:train])
    model = shape.fit(u[:train], k2)
    ens = shape.bootstrap_models(u[:train], k2, model)
    oos = s.slice(train)
    sc = scoring.evaluate(oos, v[train:], w, err, model)
    tb = scoring.tier_b(sc, sessions_per_year=block)
    ab = abstain.evaluate(oos, v[train:], w, err, model, ens, tb.passing_buckets)

    # Where the model is the baseline, the page uses the empirical baseline (history rescaled
    # to today), scored the way it is used: with a pool of the most recent sessions.
    emp_cov = None
    if model.is_null:
        emp_cov = empirical.evaluate_rolling(s, v, paths.fit_profile, train)
        cp, co, cn = empirical.collect_rolling(s, v, paths.fit_profile, train)
        calib_source = "empirical baseline"
    else:
        stop = min(train + 500, s.n)
        part = s.slice(train, stop)
        res = calibration.shape_target_skill(part, v[train:stop], w, err, model)
        cp, co, cn = res["preds"], res["outcomes"], part.n
        calib_source = "shape model simulation"
    rel = calibration.reliability(cp, co, cn)
    calib = dict(
        source=calib_source, cases=rel.n, sessions=rel.n_sessions, max_gap=round(100 * rel.max_gap(), 1),
        bins=[dict(stated=round(float(a), 3), true=round(float(b), 3), n=int(c))
              for a, b, c in zip(rel.mean_pred, rel.freq, rel.count) if c >= 50],
    )

    d = _pick_session(s, train) if session_index is None else session_index % s.n
    lo_d = max(0, d - empirical.ROLL_WINDOW)
    pool = empirical.fit(s.slice(lo_d, d), v[lo_d:d], paths.fit_profile(s.slice(lo_d, d)))
    on_range = float(s.on_high[d] - s.on_low[d])
    logp, vd = s.logp[d], v[d]
    hi_series, lo_series = s.extremes()
    minute_r = s.minute_returns()[d]
    levels_abs = {k: float(a[d]) for k, a in s.all_levels().items() if np.isfinite(a[d])}
    snaps = []
    for b in range(C.BUCKETS):
        m = b * C.BUCKET_MINUTES
        mult = paths.vol_multiplier_posterior(minute_r[:m], vd, w, err)
        if model.is_null:
            up = empirical.update(pool, model.basis, logp[: m + 1], vd, w, on_range)
        else:
            up = shape.update(model, logp[: m + 1], vd, w, mult, n_sims=4000, seed=b)
        now = logp[m]
        untouched, touched = {}, {}
        for name, lv in levels_abs.items():
            # Touched once the session's range so far contains the level.
            hit = (np.maximum.accumulate(hi_series[d, : m + 1]) >= lv) & (np.minimum.accumulate(lo_series[d, : m + 1]) <= lv)
            if hit.any():
                touched[name] = int(np.argmax(hit))
            else:
                untouched[name] = lv - now
        rows, first = [], None
        if untouched:
            if model.is_null:
                tt = empirical.target_table(pool, logp[: m + 1], vd, on_range, untouched)
            else:
                sims = shape.simulate_minutes(model, logp[: m + 1], vd, w, mult, 3000, np.random.default_rng(1000 + b))
                tt = null.target_table(sims, m, untouched)
            first = tt.first_touch
            for row in tt.rows:
                by = {bk * C.BUCKET_MINUTES: p for bk, p in row.p_by_bucket.items()}
                horizon = min(m + 60, C.MINUTES)
                rows.append(dict(
                    name=row.name, price=round(float(np.exp(levels_abs[row.name])), 1), touched=None,
                    p60=round(by[horizon], 3),
                    pcash=round(by[C.CASH_CLOSE_MINUTE], 3) if m < C.CASH_CLOSE_MINUTE else None,
                    pclose=round(row.p_by_close, 3),
                    arrival=None if row.median_arrival_minute is None else C.minute_to_clock(round(row.median_arrival_minute)),
                    # Below 5% the route rests on too few simulated arrivals to draw.
                    path=None if row.path_if_reached is None or row.p_by_close < 0.05
                    else _r(np.exp(now + row.path_if_reached), 1),
                ))
        for name, t in touched.items():
            rows.append(dict(name=name, price=round(float(np.exp(levels_abs[name])), 1), touched=C.minute_to_clock(t)))
        ln = abstain.lean(model, ens, np.diff(logp[: m + 1 : C.BUCKET_MINUTES]), vd, w, mult, tb.passing_buckets)
        snaps.append(dict(
            minute=m, clock=C.minute_to_clock(m),
            expected=_r(np.exp(now + up.expected_path), 1),
            b50=[_r(np.exp(now + up.band50[0]), 1), _r(np.exp(now + up.band50[1]), 1)],
            b90=[_r(np.exp(now + up.band90[0]), 1), _r(np.exp(now + up.band90[1]), 1)],
            p_now=round(up.p_close_above_now, 3), p_open=round(up.p_close_above_open, 3),
            range_used=round(up.range_used, 2), clock_used=round(up.clock_used, 3),
            scores=dict(so_far=_r(up.score_so_far, 1), mean=_r(up.score_mean, 1), sd=_r(up.score_sd, 1)),
            targets=rows,
            first=None if first is None else {k: round(val, 3) for k, val in first.items()},
            lean=dict(decision=ln.decision, p=round(ln.p, 3), se=round(ln.se, 3), reason=ln.reason),
            # For the in-page trade check: the factor that rescales each pool session to today.
            scale=_r(np.exp(pool.log_scale(m, vd, minute_r[:m], on_range)), 4),
        ))
    return dict(
        label=label, note=note, banner=banner, kind=kind, day=day_label, block_name=block_name,
        path=_r(np.exp(logp), 1), snaps=snaps,
        # The pool of past sessions for the in-page target-and-stop check: one-minute log
        # returns in millionths, one row per session.
        pool=[[int(x) for x in row] for row in np.round(pool.r * 1e6).astype(int)],
        shapes=[_r(bv, 4) for bv in model.basis], shape_names=SHAPE_NAMES[: len(model.basis)],
        shape_share=_r(model.basis_share, 3),
        validation=dict(
            fit_sessions=train, scored_sessions=sc.n, years=tb.years, years_positive=tb.years_positive,
            shrinkage=model.lam, is_baseline=bool(model.is_null), tier_b=bool(tb.passed),
            skill=_r(100 * tb.crps.skill, 3), skill_lo=_r(100 * tb.crps.lo, 3), skill_hi=_r(100 * tb.crps.hi, 3),
            cover50=_r((emp_cov or sc).cover50.mean(axis=0), 3), cover90=_r((emp_cov or sc).cover90.mean(axis=0), 3),
            baseline="history" if model.is_null else "shape model",
            lean_share=round(ab.share_shown, 4),
            lean_hit=None if np.isnan(ab.hit_rate) else round(ab.hit_rate, 3),
            calib=calib,
        ),
    )


def write_html(cases: list[dict], out: str | Path) -> Path:
    payload = dict(
        cases=cases, buckets=C.BUCKETS, bucket_minutes=C.BUCKET_MINUTES, minutes=C.MINUTES,
        cash_close=C.CASH_CLOSE_MINUTE, open_clock=C.SESSION_OPEN_PT,
    )
    html = TEMPLATE.read_text().replace("/*DATA*/null", json.dumps(payload, separators=(",", ":")))
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html)
    return out


def _encode_map(wm: "wavelet.WaveletMap", group: int = 3) -> list[str]:
    """One string per scale: '0' not shown, '1'-'9' strength, 'm' too near the data's edge."""
    n_scales, t = wm.ratio.shape
    cols = t // group
    ratio = np.where(wm.shown, wm.ratio, 0.0)[:, : cols * group].reshape(n_scales, cols, group).max(axis=2)
    masked = wm.masked[:, : cols * group].reshape(n_scales, cols, group).all(axis=2)
    with np.errstate(divide="ignore"):
        level = np.clip(np.round(1 + 8 * np.log(np.maximum(ratio, 1e-9) / 4) / np.log(8)), 1, 9).astype(int)
    rows = []
    for i in range(n_scales):
        chars = np.where(masked[i], "m", np.where(ratio[i] > 0, level[i].astype(str), "0"))
        rows.append("".join(chars))
    return rows


def build_diagnostic_case(label: str, note: str, window: int = 120, train: int = 1000, n: int = 3000, **sim_kw) -> dict:
    """A diagnostics case from simulated sessions."""
    return diagnostic_case_from_sessions(sim.simulate(n, **sim_kw), label, note, window, train)


def diagnostic_case_from_sessions(s, label: str, note: str, window: int = 120, train: int = 0,
                                  banner: str = "Simulated data, not NQ.") -> dict:
    n = s.n
    v = paths.vol_forecast(paths.realized_vol(s))
    keep = ~np.isnan(v)
    s, v = s.slice(int(np.argmax(keep))), v[keep]
    n, train = s.n, max(0, train - int(np.argmax(keep)))
    raw = s.bucket_returns()
    x = raw / v[:, None]
    maps = {}
    for kind in ("direction", "magnitude"):
        wm = wavelet.wavelet_map(x[-window:], kind)
        maps[kind] = dict(
            rows=_encode_map(wm), share=round(wm.share_shown, 4),
            average=_r(np.nan_to_num(wm.average, nan=1.0), 3),
            average_lo=_r(np.nan_to_num(wm.average_lo, nan=1.0), 3),
            average_hi=_r(np.nan_to_num(wm.average_hi, nan=1.0), 3),
            assessed=[bool(b) for b in ~np.isnan(wm.average)],
        )
    per = wavelet.periods()
    cs = wavelet.cross_scale(raw[train:], x[train:])
    return dict(
        label=label, note=note, banner=banner, window=window, group=3,
        periods=_r(per, 2), period_labels=[wavelet.period_label(p) for p in per],
        maps=maps,
        cross=dict(
            sessions=int(n - train), windows=cs.windows,
            magnitude=_r(cs.magnitude, 3), magnitude_p=_r(cs.magnitude_p, 3),
            direction=_r(cs.direction, 3), direction_p=_r(cs.direction_p, 3),
            agreement=_r(cs.sign_agreement, 3),
        ),
    )


def write_diagnostics_html(cases: list[dict], out: str | Path) -> Path:
    payload = dict(cases=cases, buckets=C.BUCKETS, bucket_minutes=C.BUCKET_MINUTES)
    html = DIAG_TEMPLATE.read_text().replace("/*DATA*/null", json.dumps(payload, separators=(",", ":")))
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html)
    return out
