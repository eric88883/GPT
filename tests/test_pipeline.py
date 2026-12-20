"""Pipeline checks on simulated sessions. Seeds are fixed, so results are repeatable."""

import numpy as np
import pytest

from itpe import calibration, config as C, diagnostics as D, null, paths, sim

TRAIN = 500


@pytest.fixture(scope="module")
def rw():
    s = sim.simulate(2500, seed=11)
    rv = paths.realized_vol(s)
    v = paths.vol_forecast(rv)
    w = paths.fit_profile(s.slice(0, TRAIN))
    err = paths.fit_vol_error(rv[:TRAIN], v[:TRAIN])
    return s, rv, v, w, err


@pytest.fixture(scope="module")
def momentum_x():
    s = sim.simulate(2500, seed=12, momentum=0.08)
    v = paths.vol_forecast(paths.realized_vol(s))
    return (s.bucket_returns() / v[:, None])[TRAIN:]


def test_session_shape(rw):
    s, _, v, _, _ = rw
    assert C.BUCKETS == 30 and C.MINUTES == 450
    x = paths.session_paths(s, v)
    assert x.shape == (s.n, C.BUCKETS + 1)
    assert np.all(x[TRAIN:, 0] == 0)
    assert np.all(s.on_high >= s.logp[:, 0]) and np.all(s.on_low <= s.logp[:, 0])


def test_vol_forecast_uses_only_the_past(rw):
    _, rv, v, _, _ = rw
    changed = rv.copy()
    changed[1000:] *= 3
    v2 = paths.vol_forecast(changed)
    assert np.allclose(v[:1001], v2[:1001], equal_nan=True)
    assert not np.isclose(v[1001], v2[1001])


def test_profile_recovered(rw):
    _, _, _, w, _ = rw
    assert np.corrcoef(w, sim.true_profile())[0, 1] > 0.99


def test_random_walk_shows_no_directional_structure(rw):
    s, _, v, _, _ = rw
    x = (s.bucket_returns() / v[:, None])[TRAIN:]
    assert D.variance_ratio_test(x, n_sur=300).p_family > 0.01
    assert D.wavelet_variance_test(x, n_sur=300).p_family > 0.01
    direction, magnitude = D.spectrum_test(x, n_sur=300)
    assert direction.p_family > 0.01
    assert magnitude.p_family < 0.01  # the daily volatility rhythm is found


def test_injected_momentum_is_detected(momentum_x):
    vr = D.variance_ratio_test(momentum_x, n_sur=300)
    assert vr.p_family < 0.01 and np.all(vr.observed > vr.hi)
    assert D.wavelet_variance_test(momentum_x, n_sur=300).p_family < 0.01


def test_formula_matches_simulation(rw):
    _, _, _, w, err = rw
    rng = np.random.default_rng(5)
    mult = (err.mean, err.sd)
    for m, dist in [(0, 0.004), (120, 0.006), (300, -0.003), (400, 0.001)]:
        sims = null.simulate_remaining(40000, m, 0.012, w, mult, rng)
        mc = null.target_table(sims, m, {"L": dist}).rows[0].p_by_close
        an = null.touch_prob_analytic(dist, m, C.MINUTES, 0.012, w, mult)
        assert abs(mc - an) < 0.015


def test_target_table_is_coherent(rw):
    _, _, _, w, err = rw
    rng = np.random.default_rng(6)
    sims = null.simulate_remaining(20000, 90, 0.012, w, (err.mean, err.sd), rng)
    tt = null.target_table(sims, 90, {"up": 0.005, "down": -0.008})
    for row in tt.rows:
        p = list(row.p_by_bucket.values())
        assert all(b >= a for a, b in zip(p, p[1:]))
        assert p[-1] == pytest.approx(row.p_by_close)
        assert 90 < row.median_arrival_minute <= C.MINUTES
    assert sum(tt.first_touch.values()) == pytest.approx(1.0)
    assert tt.first_touch["up"] > tt.first_touch["down"]  # the nearer level wins more often


def test_touch_probabilities_come_true(rw):
    s, _, v, w, err = rw
    oos = s.slice(TRAIN)
    p, o, n = calibration.collect(oos, v[TRAIN:], w, err)
    rel = calibration.reliability(p, o, n)
    assert rel.max_gap() < 0.05  # spec Section 7, Tier A threshold
    p0, o0, _ = calibration.collect(oos, v[TRAIN:], w, err, update_vol=False)
    assert rel.brier < calibration.reliability(p0, o0, n).brier  # the in-session update helps
