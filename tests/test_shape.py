"""Shape model, updater, and Tier A/B scoring on simulated sessions."""

import numpy as np
import pytest

from itpe import config as C, diagnostics as D, paths, scoring, shape, sim

TRAIN, N = 900, 1800


def build(seed, momentum):
    s = sim.simulate(N, seed=seed, momentum=momentum)
    rv = paths.realized_vol(s)
    v = paths.vol_forecast(rv)
    w = paths.fit_profile(s.slice(0, TRAIN))
    err = paths.fit_vol_error(rv[:TRAIN], v[:TRAIN])
    u = shape.standardized_returns(s, v, w)
    model = shape.fit(u[:TRAIN], paths.k2(rv[:TRAIN], v[:TRAIN]))
    sc = scoring.evaluate(s.slice(TRAIN), v[TRAIN:], w, err, model)
    return dict(s=s, v=v, w=w, err=err, u=u, model=model, scores=sc)


@pytest.fixture(scope="module")
def rw():
    return build(11, 0.0)


@pytest.fixture(scope="module")
def mom():
    return build(13, 0.25)


def test_random_walk_produces_sine_like_shapes(rw):
    # The warning in spec Section 3: these shapes appear in pure noise.
    changes = [int((np.diff(np.sign(b)) != 0).sum()) for b in rw["model"].basis]
    assert changes == [0, 1, 2, 3]
    assert rw["model"].basis_share[0] > 0.7


def test_random_walk_selects_the_baseline(rw):
    assert rw["model"].is_null
    tb = scoring.tier_b(rw["scores"])
    assert not tb.passed
    assert np.allclose(tb.crps.skill, 0) and np.allclose(tb.brier.skill, 0)


def test_tier_a_band_coverage_on_random_walk(rw):
    c50, c90 = rw["scores"].cover50.mean(axis=0), rw["scores"].cover90.mean(axis=0)
    assert np.all(np.abs(c50 - 0.50) < 0.03)  # spec Section 7, Tier A threshold
    assert np.all(np.abs(c90 - 0.90) < 0.03)


def test_momentum_is_learned_and_passes_tier_b(mom):
    assert mom["model"].lam > 0
    tb = scoring.tier_b(mom["scores"])
    assert tb.passed and len(tb.passing_buckets) >= 10
    assert tb.years_positive > tb.years / 2
    # The half-to-half persistence test is not asserted here: it has low power against
    # short-lived momentum (see spec Section 16). The scaling test is the one that catches it.


def test_random_walk_shows_no_persistence(rw):
    p = D.persistence_test(rw["u"][TRAIN:], rw["model"].basis, n_perm=500)
    assert p.half_to_half_p > 0.01 and np.all(p.day_to_day_p > 0.01)


def test_update_outputs(rw):
    s, v, w, err, model = (rw[k] for k in ("s", "v", "w", "err", "model"))
    d, minute = 1200, 180
    mult = paths.vol_multiplier_posterior(s.minute_returns()[d, :minute], v[d], w, err)
    up = shape.update(model, s.logp[d, : minute + 1], v[d], w, mult, n_sims=20000)
    rem = C.BUCKETS - 12
    assert up.bucket == 12 and up.expected_path.shape == (rem,)
    assert np.all(up.band90[0] <= up.band50[0]) and np.all(up.band50[1] <= up.band90[1])
    # Under the baseline the expected remaining path is flat at the current price.
    assert np.all(np.abs(up.expected_path) < 0.1 * up.band50[1])
    assert abs(up.p_close_above_now - 0.5) < 0.02
    assert 0 < up.clock_used < 1 and up.range_used > 0
    assert np.all(np.diff(up.band90[1]) > 0)  # the fan widens with horizon
    with pytest.raises(ValueError):
        shape.update(model, s.logp[d, : minute + 2], v[d], w, mult)


def test_update_leans_with_momentum(mom):
    s, v, w, err, model = (mom[k] for k in ("s", "v", "w", "err", "model"))
    r = s.bucket_returns()
    d = TRAIN + int(np.argmax(r[TRAIN:, 11]))  # a session with a strong up bucket just before 09:30
    mult = paths.vol_multiplier_posterior(s.minute_returns()[d, :180], v[d], w, err)
    up = shape.update(model, s.logp[d, :181], v[d], w, mult, n_sims=20000)
    assert up.expected_path[0] > 0 and up.p_close_above_now > 0.5
