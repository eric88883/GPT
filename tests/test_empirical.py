"""The empirical baseline (fat-tail fix) on simulated sessions."""

import numpy as np
import pytest

from itpe import calibration, config as C, empirical as E, paths, sim

T, N = 600, 1100


@pytest.fixture(scope="module")
def world():
    s = sim.simulate(N, seed=11)
    v = paths.vol_forecast(paths.realized_vol(s))
    w = paths.fit_profile(s.slice(0, T))
    return s, v, w, E.fit(s.slice(0, T), v[:T], w)


def test_pool_has_no_directional_view(world):
    s, v, w, pool = world
    d, m = 800, 180
    cum, hi, lo = pool.remaining(m, v[d], s.minute_returns()[d, :m], float(s.on_high[d] - s.on_low[d]))
    assert cum.shape == (2 * pool.n, C.MINUTES - m)
    assert np.allclose(cum.mean(axis=0), 0)                 # each path is used in both directions
    assert np.all(hi >= cum - 1e-12) and np.all(lo <= cum + 1e-12)
    assert (cum[:, -1] > 0).mean() == pytest.approx(0.5, abs=0.01)


def test_rescaling_follows_todays_volatility(world):
    s, v, w, pool = world
    r = s.minute_returns()[800, :180]
    on = float(s.on_high[800] - s.on_low[800])
    calm = pool.remaining(180, v[800], r, on)[0][:, -1].std()
    hot = pool.remaining(180, v[800], 2 * r, on)[0][:, -1].std()
    double_v = pool.remaining(180, 2 * v[800], 2 * r, on)[0][:, -1].std()
    assert calm < hot < 2.01 * calm       # a hotter morning widens the rest of the day, by less than in proportion
    assert double_v == pytest.approx(2 * calm, rel=1e-6)
    assert 0 < pool.beta_on <= 1 and np.all((pool.beta[1:] > 0.3) & (pool.beta[1:] <= 1.5))


def test_bands_are_calibrated_where_the_bell_curve_was_already_right(world):
    s, v, w, pool = world
    cov = E.evaluate(pool, s.slice(T, T + 300), v[T : T + 300])
    # The last three update times are left out: with one or two 15-minute steps left, each
    # session contributes almost a single yes or no, and 300 sessions cannot pin that down.
    assert np.all(np.abs(cov.cover50.mean(axis=0)[:27] - 0.5) < 0.06)
    assert np.all(np.abs(cov.cover90.mean(axis=0)[:27] - 0.9) < 0.05)
    assert abs(cov.cover50.mean() - 0.5) < 0.02 and abs(cov.cover90.mean() - 0.9) < 0.02


def test_target_odds_come_true(world):
    s, v, w, pool = world
    p, o, n = E.collect(pool, s.slice(T, T + 300), v[T : T + 300])
    rel = calibration.reliability(p, o, n)
    assert abs(p.mean() - o.mean()) < 0.03
    assert rel.brier < 0.17 and rel.max_gap(100) < 0.10


def test_rolling_pool_scores_every_session_once(world):
    s, v, w, _ = world
    cov = E.evaluate_rolling(s, v, paths.fit_profile, N - 60)
    assert cov.cover50.shape == (60, C.BUCKETS)
