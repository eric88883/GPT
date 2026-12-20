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

from itpe import calibration, config as C, diagnostics as D, null, paths, sim  # noqa: E402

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


if __name__ == "__main__":
    main()
