"""Run the pipeline on simulated sessions and print a validation report.

Usage: python scripts/run_sim_validation.py

Expected on a simulated random walk: diagnostics find no directional
structure, the magnitude spectrum shows the daily rhythm, and target-table
probabilities come true at the stated rates. A second run with momentum
injected confirms the diagnostics detect structure when it exists.
"""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from itpe import abstain, calibration, config as C, diagnostics as D, null, paths, scoring, shape, sim  # noqa: E402

TRAIN = 500
N = 2500


def prepare(seed, momentum=0.0):
    s = sim.simulate(N, seed=seed, momentum=momentum)
    rv = paths.realized_vol(s)
    v = paths.vol_forecast(rv)
    w = paths.fit_profile(s.slice(0, TRAIN))
    err = paths.fit_vol_error(rv[:TRAIN], v[:TRAIN])
    return s, rv, v, w, err


def show_band(title, r):
    print(f"  {title}: family-wise p = {r.p_family:.3f}")
    for lab, o, lo, hi in zip(r.labels, r.observed, r.lo, r.hi):
        flag = "OUTSIDE" if (o < lo or o > hi) else "inside"
        print(f"    {lab:>7}: observed {o:.3f}  band [{lo:.3f}, {hi:.3f}]  {flag}")


def diagnostics(label, s, v):
    x = (s.bucket_returns() / v[:, None])[TRAIN:]
    print(f"\n== Diagnostics: {label} ({x.shape[0]} sessions, {C.BUCKETS} buckets) ==")
    show_band("Variance ratios (14.1)", D.variance_ratio_test(x))
    show_band("Wavelet variance (14.4 part 1)", D.wavelet_variance_test(x))
    a, b = D.spectrum_test(x)
    print(f"  Spectrum, direction (14.2): family-wise p = {a.p_family:.3f}; "
          f"{int(a.outside.sum())} of {len(a.labels)} frequencies outside the 99% band")
    harm = [f for f in (1.0, 2.0, 3.0) if f in b.labels]
    hp = ", ".join(f"{f:g}/session: {b.observed[b.labels.index(f)]:.1f}x" for f in harm)
    print(f"  Spectrum, magnitude (14.2): family-wise p = {b.p_family:.3f}; power at daily harmonics {hp}")


def show_reliability(title, rel):
    print(f"  {title}: {rel.n} cases from {rel.n_sessions} sessions, Brier {rel.brier:.4f}, "
          f"largest gap {100 * rel.max_gap():.1f} points")
    for lo, hi, c, mp, fr in zip(rel.bin_lo, rel.bin_hi, rel.count, rel.mean_pred, rel.freq):
        if c >= 50:
            print(f"    stated {lo:.1f}-{hi:.1f}: n={c:5d}  mean stated {mp:.3f}  came true {fr:.3f}")


def main():
    s, rv, v, w, err = prepare(seed=11)
    print(f"Simulated {N} sessions, {C.SESSION_OPEN_PT} to {C.SESSION_CLOSE_PT} Pacific. "
          f"First {TRAIN} used to fit the volatility profile and forecast error; the rest scored.")
    print(f"Volatility forecast error (log): mean {err.mean:+.3f}, sd {err.sd:.3f}")

    diagnostics("random walk", s, v)
    sm, _, vm, _, _ = prepare(seed=12, momentum=0.08)
    diagnostics("momentum 0.08 injected", sm, vm)

    print("\n== Target table calibration (Tier A), overnight high and low ==")
    oos = s.slice(TRAIN)
    for title, kw in [
        ("Touch by close, with in-session volatility update", dict()),
        ("Touch by close, without the update", dict(update_vol=False)),
        ("Touch within 60 minutes, with update", dict(window=60)),
    ]:
        p, o, n = calibration.collect(oos, v[TRAIN:], w, err, **kw)
        show_reliability(title, calibration.reliability(p, o, n))

    print("\n== Formula versus simulation cross-check ==")
    rng = np.random.default_rng(5)
    mult = (err.mean, err.sd)
    for m, dist in [(0, 0.004), (120, 0.006), (300, -0.003), (400, 0.001)]:
        sims = null.simulate_remaining(40000, m, 0.012, w, mult, rng)
        mc = null.target_table(sims, m, {"L": dist}).rows[0].p_by_close
        an = null.touch_prob_analytic(dist, m, C.MINUTES, 0.012, w, mult)
        print(f"  {C.minute_to_clock(m)} distance {dist:+.4f}: simulation {mc:.4f}  formula {an:.4f}  gap {abs(mc - an):.4f}")

    print("\n== Example target table at 08:00 Pacific ==")
    sims = null.simulate_remaining(20000, 90, 0.012, w, mult, rng)
    tt = null.target_table(sims, 90, {"overnight_high": 0.005, "overnight_low": -0.008})
    for row in tt.rows:
        by = {C.minute_to_clock(b * C.BUCKET_MINUTES): p for b, p in row.p_by_bucket.items()}
        picks = ", ".join(f"by {t} {by[t]:.2f}" for t in ("09:00", "11:00", "13:00", "14:00"))
        print(f"  {row.name} ({row.distance:+.4f}): {picks}; "
              f"typical arrival {C.minute_to_clock(round(row.median_arrival_minute))} if reached")
    print("  First touched: " + ", ".join(f"{k} {p:.2f}" for k, p in tt.first_touch.items()))

    shape_section()


def shape_case(label, seed, momentum, train=1000, n=3000):
    s = sim.simulate(n, seed=seed, momentum=momentum)
    rv = paths.realized_vol(s)
    v = paths.vol_forecast(rv)
    w = paths.fit_profile(s.slice(0, train))
    err = paths.fit_vol_error(rv[:train], v[:train])
    u = shape.standardized_returns(s, v, w)
    model = shape.fit(u[:train], paths.k2(rv[:train], v[:train]))
    sc = scoring.evaluate(s.slice(train), v[train:], w, err, model)
    tb = scoring.tier_b(sc)
    c50, c90 = sc.cover50.mean(axis=0), sc.cover90.mean(axis=0)
    pers = D.persistence_test(u[train:], model.basis)
    print(f"\n-- {label}: {train} sessions to fit, {sc.n} scored --")
    print(f"  Shrinkage chosen: covariance weight {model.lam}, drift weight {model.kappa}"
          + ("  (model equals the random-walk baseline)" if model.is_null else ""))
    changes = [int((np.diff(np.sign(b)) != 0).sum()) for b in model.basis]
    print(f"  Descriptive shapes: variance shares {np.round(model.basis_share, 3).tolist()}, bends {changes}")
    print(f"  Tier A band coverage across the 30 update times: 50% band {c50.min():.3f} to {c50.max():.3f}, "
          f"90% band {c90.min():.3f} to {c90.max():.3f}")
    sig = int(tb.crps.significant.sum())
    print(f"  Tier B: {'PASS' if tb.passed else 'no pass'}; path skill significant at {sig} of {C.BUCKETS} update times; "
          f"positive in {tb.years_positive} of {tb.years} simulated years")
    for b in (2, 10, 20, 28):
        print(f"    {C.minute_to_clock(b * C.BUCKET_MINUTES)}: path skill {100 * tb.crps.skill[b]:+.2f}% "
              f"[{100 * tb.crps.lo[b]:+.2f}, {100 * tb.crps.hi[b]:+.2f}]   direction skill {100 * tb.brier.skill[b]:+.2f}% "
              f"[{100 * tb.brier.lo[b]:+.2f}, {100 * tb.brier.hi[b]:+.2f}]")
    print(f"  Persistence: first half to second half correlation {pers.half_to_half:+.3f} (p {pers.half_to_half_p:.3f}); "
          f"day to day by shape {np.round(pers.day_to_day, 3).tolist()} (smallest p {pers.day_to_day_p.min():.3f})")
    ens = shape.bootstrap_models(u[:train], paths.k2(rv[:train], v[:train]), model)
    ab = abstain.evaluate(s.slice(train), v[train:], w, err, model, ens, tb.passing_buckets)
    if ab.n_shown:
        print(f"  Abstention: a lean shown in {ab.n_shown} of {ab.n_cases} cases ({ab.share_shown:.1%}); "
              f"right {ab.hit_rate:.1%} of the time [{ab.hit_rate_lo:.1%}, {ab.hit_rate_hi:.1%}]; "
              f"Brier {ab.brier_shown:.4f} against {ab.brier_even:.4f} for even odds")
    else:
        print(f"  Abstention: no lean shown in any of {ab.n_cases} cases")
    return s, v, w, err, model


def shape_section():
    print("\n== Shape model and 15-minute updater (Tiers A and B) ==")
    shape_case("random walk", 11, 0.0)
    shape_case("momentum 0.08", 12, 0.08)
    s, v, w, err, model = shape_case("momentum 0.25", 13, 0.25)
    d, minute = 1500, 180
    mult = paths.vol_multiplier_posterior(s.minute_returns()[d, :minute], v[d], w, err)
    up = shape.update(model, s.logp[d, : minute + 1], v[d], w, mult)
    print(f"\n  Example update at {C.minute_to_clock(minute)} Pacific (momentum 0.25 case, one session):")
    print(f"    range used {up.range_used:.2f} of expected; volatility clock {up.clock_used:.0%} elapsed")
    print(f"    P(close above now) {up.p_close_above_now:.2f}; P(close above open) {up.p_close_above_open:.2f}")
    print(f"    expected move to close {up.expected_path[-1]:+.5f}; 50% band [{up.band50[0, -1]:+.5f}, {up.band50[1, -1]:+.5f}]; "
          f"90% band [{up.band90[0, -1]:+.5f}, {up.band90[1, -1]:+.5f}]")
    print(f"    shape scores so far {np.round(up.score_so_far, 1).tolist()}; expected at close {np.round(up.score_mean, 1).tolist()} "
          f"(sd {np.round(up.score_sd, 1).tolist()})")


if __name__ == "__main__":
    main()
