"""Shape model, updater, and Tier A/B scoring on simulated sessions."""

import numpy as np
import pytest

from itpe import abstain, config as C, diagnostics as D, paths, scoring, shape, sim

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
    ens = shape.bootstrap_models(u[:TRAIN], paths.k2(rv[:TRAIN], v[:TRAIN]), model)
    return dict(s=s, v=v, w=w, err=err, u=u, model=model, scores=sc, ens=ens)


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


def test_bands_stay_calibrated_when_structure_exists(mom):
    # Band-width fix: before it, 50% coverage fell to about 0.45 in this case.
    c50, c90 = mom["scores"].cover50.mean(axis=0), mom["scores"].cover90.mean(axis=0)
    assert np.all(np.abs(c50 - 0.50) < 0.04)
    assert np.all(np.abs(c90 - 0.90) < 0.03)


def test_formula_probability_matches_simulation(mom):
    s, v, w, err, model = (mom[k] for k in ("s", "v", "w", "err", "model"))
    for d, minute in ((1000, 0), (1200, 180), (1500, 390)):
        mult = paths.vol_multiplier_posterior(s.minute_returns()[d, :minute], v[d], w, err)
        up = shape.update(model, s.logp[d, : minute + 1], v[d], w, mult, n_sims=40000, seed=d)
        obs = np.diff(s.logp[d, : minute + 1 : C.BUCKET_MINUTES])
        assert abs(up.p_close_above_now - shape.p_close_above_now(model, obs, v[d], w, mult)[0]) < 0.01


def test_abstention_never_leans_on_a_random_walk(rw):
    s, v, w, err, model, ens = (rw[k] for k in ("s", "v", "w", "err", "model", "ens"))
    tb = scoring.tier_b(rw["scores"])
    rep = abstain.evaluate(s.slice(TRAIN), v[TRAIN:], w, err, model, ens, tb.passing_buckets)
    assert rep.n_shown == 0 and rep.share_shown == 0
    obs = np.diff(s.logp[1200, :181:15])
    assert abstain.lean(model, ens, obs, v[1200], w, (err.mean, err.sd), tb.passing_buckets).decision == abstain.NO_EDGE


def test_abstention_leans_selectively_and_correctly_with_momentum(mom):
    s, v, w, err, model, ens = (mom[k] for k in ("s", "v", "w", "err", "model", "ens"))
    tb = scoring.tier_b(mom["scores"])
    rep = abstain.evaluate(s.slice(TRAIN), v[TRAIN:], w, err, model, ens, tb.passing_buckets)
    assert 0.01 < rep.share_shown < 0.5          # most of the time it says nothing
    assert rep.hit_rate_lo > 0.5                 # when it speaks, it is right more often than not
    assert rep.brier_shown < rep.brier_even
    # Find a case where a lean is shown, then confirm it is refused once that
    # update time is no longer on the Tier B list.
    b = int(np.argmax(rep.shown_by_bucket))
    r = s.minute_returns()
    found = None
    for d in range(TRAIN, s.n):
        mult = paths.vol_multiplier_posterior(r[d, : b * 15], v[d], w, err)
        obs = np.diff(s.logp[d, : b * 15 + 1 : 15])
        got = abstain.lean(model, ens, obs, v[d], w, mult, passing_buckets=[b])
        if got.decision != abstain.NO_EDGE:
            found = (obs, v[d], mult, got)
            break
    assert found is not None
    obs, vd, mult, got = found
    assert (got.decision == abstain.UP) == (got.p > 0.5)
    assert abs(got.p - 0.5) > 2 * got.se
    assert abstain.lean(model, ens, obs, vd, w, mult, passing_buckets=[]).decision == abstain.NO_EDGE
