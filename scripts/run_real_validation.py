"""Build sessions from Sierra Chart NQ files and run the validation on them.

Usage: python scripts/run_real_validation.py "D:\\SierraChart\\Data" [--rebuild]

Reads .scid files only. Writes inside this project folder only:
  data/nq_sessions.npz            one-minute sessions built from the tick files (not committed)
  reports/real_validation.txt     this report
  reports/session_view_nq.html    the session view on the latest session
  reports/diagnostics_nq.html     the structure diagnostics on the latest 120 sessions
"""

import re
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from itpe import abstain, calibration, config as C, diagnostics as D, empirical, paths, scoring, shape, sierra, viz, wavelet  # noqa: E402

TRAIN = 250
BLOCK = 125  # out-of-sample block for the "holds across periods" test: about half a year

lines = []


def say(text=""):
    print(text, flush=True)
    lines.append(text)


def band(title, r):
    say(f"  {title}: family-wise p = {r.p_family:.3f}")
    for lab, o, lo, hi in zip(r.labels, r.observed, r.lo, r.hi):
        say(f"    {lab:>7}: observed {o:.3f}  band [{lo:.3f}, {hi:.3f}]  {'OUTSIDE' if (o < lo or o > hi) else 'inside'}")


def reliability(title, rel):
    say(f"  {title}: {rel.n} cases from {rel.n_sessions} sessions, Brier {rel.brier:.4f}, largest gap {100 * rel.max_gap(30):.1f} points")
    for lo, hi, c, mp, fr in zip(rel.bin_lo, rel.bin_hi, rel.count, rel.mean_pred, rel.freq):
        if c >= 30:
            say(f"    stated {lo:.1f}-{hi:.1f}: n={c:4d}  mean stated {mp:.3f}  came true {fr:.3f}")


def main():
    data_dir = Path(sys.argv[1])
    cache = ROOT / "data" / "nq_sessions.npz"
    cache.parent.mkdir(exist_ok=True)
    (ROOT / "reports").mkdir(exist_ok=True)

    say("== Data ==")
    if cache.exists() and "--rebuild" not in sys.argv:
        real = sierra.load(cache)
        say(f"Loaded {len(real.days)} sessions from {cache.name}")
    else:
        files = sorted(p for p in data_dir.glob("NQ*.scid") if re.match(r"^NQ[HMUZ]\d{1,2}[-_.]", p.name) and "OPT" not in p.name)
        say(f"Reading {len(files)} NQ futures files from {data_dir} (read-only)")
        real = sierra.build(files, log=say)
        sierra.save(real, cache)
        say(f"Skipped dates: {len(real.skipped)}")
        for day, why in real.skipped:
            say(f"    {day} {why}")
    s, days = real.sessions, real.days
    say(f"Sessions: {s.n}, from {days[0]} to {days[-1]}. Session {C.SESSION_OPEN_PT} to {C.SESSION_CLOSE_PT} Pacific.")
    gaps = [(a, b) for a, b in zip(days, days[1:]) if (b - a).days > 5]
    for a, b in gaps:
        say(f"  Gap in coverage: no sessions between {a} and {b}")
    if s.n < TRAIN + 100:
        say("Too few sessions to validate.")
        return

    rv = paths.realized_vol(s)
    v = paths.vol_forecast(rv)
    w = paths.fit_profile(s.slice(0, TRAIN))
    err = paths.fit_vol_error(rv[:TRAIN], v[:TRAIN])
    k2 = paths.k2(rv[:TRAIN], v[:TRAIN])
    ok = ~np.isnan(v)
    say(f"Fitted on the first {TRAIN} sessions (to {days[TRAIN - 1]}); scored on the remaining {s.n - TRAIN} (from {days[TRAIN]}).")
    say(f"Median session realized volatility {100 * np.median(rv):.2f}%. Volatility forecast error (log): mean {err.mean:+.3f}, sd {err.sd:.3f}")
    wb = shape.bucket_weights(w)
    say("Share of session volatility by hour from 06:30: " + ", ".join(f"{100 * wb[i:i + 4].sum():.0f}%" for i in range(0, 28, 4)) + f", last 30 min {100 * wb[28:].sum():.0f}%")

    x = (s.bucket_returns() / v[:, None])[ok]
    say(f"\n== Diagnostics on all {x.shape[0]} sessions with a volatility forecast ==")
    band("Variance ratios (14.1)", D.variance_ratio_test(x, n_sur=1000))
    band("Wavelet variance (14.4 part 1)", D.wavelet_variance_test(x, n_sur=1000))
    a, b = D.spectrum_test(x, n_sur=1000)
    say(f"  Spectrum, direction (14.2): family-wise p = {a.p_family:.3f}; {int(a.outside.sum())} of {len(a.labels)} frequencies outside the 99% band")
    say(f"  Spectrum, magnitude (14.2): family-wise p = {b.p_family:.3f}; power at daily harmonics "
        + ", ".join(f"{f:g}/session: {b.observed[b.labels.index(f)]:.1f}x" for f in (1.0, 2.0, 3.0)))

    say("\n== Shape model and updater ==")
    u = shape.standardized_returns(s, v, w)
    model = shape.fit(u[:TRAIN], k2)
    say(f"  Shrinkage chosen: covariance weight {model.lam}, drift weight {model.kappa}"
        + ("  (the model is the random-walk baseline: no usable structure found in the fitting span)" if model.is_null else ""))
    say(f"  Descriptive shapes: variance shares {np.round(model.basis_share, 3).tolist()}, bends {[int((np.diff(np.sign(bv)) != 0).sum()) for bv in model.basis]}")
    pers = D.persistence_test(u[ok], model.basis)
    say(f"  Persistence: first half to second half correlation {pers.half_to_half:+.3f} (p {pers.half_to_half_p:.3f}); "
        f"day to day by shape {np.round(pers.day_to_day, 3).tolist()} (p {np.round(pers.day_to_day_p, 3).tolist()})")
    oos = s.slice(TRAIN)
    sc = scoring.evaluate(oos, v[TRAIN:], w, err, model)
    c50, c90 = sc.cover50.mean(axis=0), sc.cover90.mean(axis=0)
    say(f"  Tier A band coverage across the 30 update times: 50% band {c50.min():.3f} to {c50.max():.3f} (mean {c50.mean():.3f}), "
        f"90% band {c90.min():.3f} to {c90.max():.3f} (mean {c90.mean():.3f})")
    tb = scoring.tier_b(sc, sessions_per_year=BLOCK)
    say(f"  Tier B: {'PASS' if tb.passed else 'no pass'}; path skill significant at {int(tb.crps.significant.sum())} of {C.BUCKETS} update times; "
        f"positive in {tb.years_positive} of {tb.years} blocks of {BLOCK} sessions")
    for bk in (2, 10, 20, 28):
        say(f"    {C.minute_to_clock(bk * C.BUCKET_MINUTES)}: path skill {100 * tb.crps.skill[bk]:+.2f}% [{100 * tb.crps.lo[bk]:+.2f}, {100 * tb.crps.hi[bk]:+.2f}]   "
            f"direction skill {100 * tb.brier.skill[bk]:+.2f}% [{100 * tb.brier.lo[bk]:+.2f}, {100 * tb.brier.hi[bk]:+.2f}]")
    ens = shape.bootstrap_models(u[:TRAIN], k2, model)
    ab = abstain.evaluate(oos, v[TRAIN:], w, err, model, ens, tb.passing_buckets)
    say(f"  Abstention: a lean shown in {ab.n_shown} of {ab.n_cases} cases"
        + (f" ({ab.share_shown:.1%}); right {ab.hit_rate:.1%} [{ab.hit_rate_lo:.1%}, {ab.hit_rate_hi:.1%}]" if ab.n_shown else ""))

    say("\n== Target odds calibration (Tier A): overnight high and low, touches read from one-minute highs and lows ==")
    p, o, n = calibration.collect(oos, v[TRAIN:], w, err)
    reliability("Touch by close, trailing volatility forecast", calibration.reliability(p, o, n))
    ov = paths.fit_overnight_vol(s.slice(0, TRAIN), rv[:TRAIN], v[:TRAIN])
    say(f"  Overnight range adjustment fitted on the first {TRAIN}: slope {ov.b:+.3f}, residual sd {ov.sd:.3f} (was {err.sd:.3f})")
    errs = ov.errors(oos, np.nan_to_num(v[TRAIN:], nan=1.0))
    p2, o2, _ = calibration.collect(oos, v[TRAIN:], w, errs)
    reliability("Touch by close, with the overnight range in the volatility forecast", calibration.reliability(p2, o2, n))
    p3, o3, _ = calibration.collect(oos, v[TRAIN:], w, errs, window=60)
    reliability("Touch within 60 minutes, with the overnight range", calibration.reliability(p3, o3, n))
    base = float(o.mean())
    say(f"  For reference: a fixed guess of {base:.2f} for every case would score Brier {float(((base - o) ** 2).mean()):.4f}")

    say("\n== Fat-tail fix: empirical baseline (history rescaled to today, each session used in both directions) ==")
    pool = empirical.fit(s.slice(0, TRAIN), v[:TRAIN], w)
    say(f"  Pool: {pool.n} sessions from the fitting span, {2 * pool.n} remaining paths per forecast")
    say(f"  Share of an activity gap carried forward: overnight range {pool.beta_on:.2f}; intraday at 07:00 {pool.beta[2]:.2f}, 09:00 {pool.beta[10]:.2f}, 11:30 {pool.beta[20]:.2f}, 13:30 {pool.beta[28]:.2f}")
    cov = empirical.evaluate(pool, oos, v[TRAIN:])
    base = scoring.evaluate(oos, v[TRAIN:], w, err, shape.null_model())
    e50, e90, g50, g90 = cov.cover50.mean(axis=0), cov.cover90.mean(axis=0), base.cover50.mean(axis=0), base.cover90.mean(axis=0)
    say(f"  50% band coverage across the 30 update times:  bell curve {g50.min():.3f} to {g50.max():.3f} (mean {g50.mean():.3f});  empirical {e50.min():.3f} to {e50.max():.3f} (mean {e50.mean():.3f})")
    say(f"  90% band coverage across the 30 update times:  bell curve {g90.min():.3f} to {g90.max():.3f} (mean {g90.mean():.3f});  empirical {e90.min():.3f} to {e90.max():.3f} (mean {e90.mean():.3f})")
    say("  50% band by update time, empirical: " + " ".join(f"{x:.2f}" for x in e50))
    say("  90% band by update time, empirical: " + " ".join(f"{x:.2f}" for x in e90))
    sk = scoring.skill(cov.crps, base.crps_null)
    say(f"  Path forecast score, empirical against bell curve: {100 * (1 - cov.crps.mean() / base.crps_null.mean()):+.2f}% overall; "
        f"better with a 95% interval above zero at {int(sk.significant.sum())} of {C.BUCKETS} update times")
    worst50, worst90 = float(np.abs(e50 - 0.5).max()), float(np.abs(e90 - 0.9).max())
    say(f"  Tier A band test (within 3 points at every update time): 50% band worst gap {100 * worst50:.1f} points, 90% band worst gap {100 * worst90:.1f} points: "
        + ("PASS" if max(worst50, worst90) < 0.03 else "not met"))
    pe, oe, ne = empirical.collect(pool, oos, v[TRAIN:])
    reliability("Target odds, touch by close, empirical baseline", calibration.reliability(pe, oe, ne))
    pe6, oe6, _ = empirical.collect(pool, oos, v[TRAIN:], window=60)
    reliability("Target odds, touch within 60 minutes, empirical baseline", calibration.reliability(pe6, oe6, ne))
    say("  -- As used live: pool of the most recent 200 sessions, rebuilt every 20 --")
    rc = empirical.evaluate_rolling(s, v, paths.fit_profile, TRAIN)
    r50, r90 = rc.cover50.mean(axis=0), rc.cover90.mean(axis=0)
    rng = np.random.default_rng(0)
    idx = rng.integers(0, rc.cover50.shape[0], size=(2000, rc.cover50.shape[0]))
    ci50 = np.percentile(rc.cover50.mean(axis=1)[idx].mean(axis=1), [2.5, 97.5])
    ci90 = np.percentile(rc.cover90.mean(axis=1)[idx].mean(axis=1), [2.5, 97.5])
    lo_b, hi_b = np.percentile(rc.cover50[idx].mean(axis=1), [2.5, 97.5], axis=0)
    say(f"  50% band: mean {r50.mean():.3f} (95% interval {ci50[0]:.3f} to {ci50[1]:.3f}); by update time {r50.min():.3f} to {r50.max():.3f}; "
        f"0.50 outside the interval at {int(((lo_b > 0.5) | (hi_b < 0.5)).sum())} of {C.BUCKETS} update times")
    say(f"  90% band: mean {r90.mean():.3f} (95% interval {ci90[0]:.3f} to {ci90[1]:.3f}); by update time {r90.min():.3f} to {r90.max():.3f}")
    say(f"  Typical sampling error at one update time: about {100 * float(((hi_b - lo_b) / 4).mean()):.1f} points, so the 3-point test cannot be decided at this sample size")
    say(f"  Path forecast score against bell curve: {100 * (1 - rc.crps.mean() / base.crps_null.mean()):+.2f}%")
    pr, orr, nr = empirical.collect_rolling(s, v, paths.fit_profile, TRAIN)
    reliability("Target odds, touch by close, rolling pool", calibration.reliability(pr, orr, nr))
    pr6, or6, _ = empirical.collect_rolling(s, v, paths.fit_profile, TRAIN, window_minutes=60)
    reliability("Target odds, touch within 60 minutes, rolling pool", calibration.reliability(pr6, or6, nr))
    if s.levels:
        say("  -- All levels fixed by the open (overnight, prior cash session, 5-day profile of the five completed sessions before) --")
        known = {k: int(np.isfinite(a[TRAIN:]).sum()) for k, a in s.levels.items()}
        say("  Scored sessions with each level known: " + ", ".join(f"{k} {n_}" for k, n_ in known.items()))
        pa, oa, na, nm = empirical.collect_rolling(s, v, paths.fit_profile, TRAIN, all_levels=True)
        reliability("Touch by close, all levels, rolling pool", calibration.reliability(pa, oa, na))
        pa6, oa6, _, nm6 = empirical.collect_rolling(s, v, paths.fit_profile, TRAIN, window_minutes=60, all_levels=True)
        reliability("Touch within 60 minutes, all levels, rolling pool", calibration.reliability(pa6, oa6, na))
        say("  By level, touch by close (cases; mean stated; came true; Brier):")
        for k in list(dict.fromkeys(nm)):
            sel = nm == k
            say(f"    {k:<17} {int(sel.sum()):5d}   {pa[sel].mean():.3f}   {oa[sel].mean():.3f}   {((pa[sel] - oa[sel]) ** 2).mean():.4f}")
        say("  Cases from one session are not independent, so these intervals are narrower than they look.")
    for name, pp, oo in (("bell curve", p2, o2), ("empirical", pe, oe), ("rolling pool", pr, orr)):
        hi_bin = pp >= 0.6
        say(f"  Stated 60% or more, {name}: {int(hi_bin.sum())} cases, mean stated {pp[hi_bin].mean():.3f}, came true {oo[hi_bin].mean():.3f}; "
            f"all cases: mean stated {pp.mean():.3f}, came true {oo.mean():.3f}")

    say("\n== Slow-to-fast link (14.4 part 3) ==")
    cs = wavelet.cross_scale(s.bucket_returns()[ok], x)
    for i, win in enumerate(cs.windows):
        say(f"  look-back {win:2d} sessions: size of moves {cs.magnitude[i]:+.2f} (p {cs.magnitude_p[i]:.3f}); "
            f"direction {cs.direction[i]:+.2f} (p {cs.direction_p[i]:.3f}); 15-minute moves going the slow way {100 * cs.sign_agreement[i]:.1f}%")

    say("\n== Pages ==")
    last = s.n - 1
    case = viz.case_from_sessions(
        s, "NQ", f"Real NQ data from your Sierra files, session of {days[last]}. Fitted on the first {TRAIN} sessions.",
        TRAIN, banner="Real NQ data.", kind="real NQ", session_index=last, day_label=str(days[last]),
        block=BLOCK, block_name=f"blocks of {BLOCK} sessions")
    say(f"  {viz.write_html([case], ROOT / 'reports' / 'session_view_nq.html')}")
    import json
    (ROOT / "data" / "validation_nq.json").write_text(json.dumps(case["validation"]))
    dcase = viz.diagnostic_case_from_sessions(
        s, "NQ", f"Real NQ data from your Sierra files, the 120 sessions to {days[last]}.", train=0, banner="Real NQ data.")
    say(f"  {viz.write_diagnostics_html([dcase], ROOT / 'reports' / 'diagnostics_nq.html')}")
    for kind in ("direction", "magnitude"):
        say(f"  Wavelet map, {kind}: {100 * dcase['maps'][kind]['share']:.2f}% of assessed cells clear the test")

    (ROOT / "reports" / "real_validation.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
