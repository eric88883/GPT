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

from . import abstain, config as C, null, paths, scoring, shape, sim

TEMPLATE = Path(__file__).parent / "templates" / "session_view.html"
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
    s = sim.simulate(n, seed=seed, momentum=momentum)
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
    tb = scoring.tier_b(sc)
    ab = abstain.evaluate(oos, v[train:], w, err, model, ens, tb.passing_buckets)

    d = _pick_session(s, train)
    logp, vd = s.logp[d], v[d]
    minute_r = s.minute_returns()[d]
    levels_abs = {"Overnight high": s.on_high[d], "Overnight low": s.on_low[d]}
    snaps = []
    for b in range(C.BUCKETS):
        m = b * C.BUCKET_MINUTES
        mult = paths.vol_multiplier_posterior(minute_r[:m], vd, w, err)
        up = shape.update(model, logp[: m + 1], vd, w, mult, n_sims=4000, seed=b)
        now = logp[m]
        untouched, touched = {}, {}
        for name, lv in levels_abs.items():
            above = lv >= logp[0]
            hit = logp[: m + 1] >= lv if above else logp[: m + 1] <= lv
            if hit.any():
                touched[name] = int(np.argmax(hit))
            else:
                untouched[name] = lv - now
        rows, first = [], None
        if untouched:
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
        ))
    return dict(
        label=label, note=note,
        path=_r(np.exp(logp), 1), snaps=snaps,
        shapes=[_r(bv, 4) for bv in model.basis], shape_names=SHAPE_NAMES[: len(model.basis)],
        shape_share=_r(model.basis_share, 3),
        validation=dict(
            fit_sessions=train, scored_sessions=sc.n, years=tb.years, years_positive=tb.years_positive,
            shrinkage=model.lam, is_baseline=bool(model.is_null), tier_b=bool(tb.passed),
            skill=_r(100 * tb.crps.skill, 3), skill_lo=_r(100 * tb.crps.lo, 3), skill_hi=_r(100 * tb.crps.hi, 3),
            cover50=_r(sc.cover50.mean(axis=0), 3), cover90=_r(sc.cover90.mean(axis=0), 3),
            lean_share=round(ab.share_shown, 4),
            lean_hit=None if np.isnan(ab.hit_rate) else round(ab.hit_rate, 3),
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
