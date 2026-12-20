"""Wavelet map and cross-scale link on simulated sessions."""

import numpy as np
import pytest

from itpe import config as C, paths, sim, viz, wavelet as W

N, WIN = 2000, 120


def returns(**kw):
    s = sim.simulate(N, **kw)
    v = paths.vol_forecast(paths.realized_vol(s))
    raw = s.bucket_returns()
    return raw, raw / v[:, None]


def test_periods_and_labels():
    per = W.periods()
    assert per[0] == pytest.approx(2) and per[-1] == pytest.approx(20 * C.BUCKETS)
    assert W.period_label(2) == "30 min" and W.period_label(C.BUCKETS) == "1 session"
    assert W.period_label(20 * C.BUCKETS) == "20 sessions"


def test_cwt_finds_a_known_rhythm():
    t = np.arange(3000)
    x = np.sin(2 * np.pi * t / 40) + 0.01 * np.random.default_rng(0).normal(size=t.size)
    per = W.periods()
    power = W.cwt_power(x, per)[:, 500:2500].mean(axis=1)
    assert per[np.argmax(power)] == pytest.approx(40, rel=0.15)


def test_direction_map_is_empty_on_a_random_walk():
    _, x = returns(seed=11)
    m = W.wavelet_map(x[-WIN:], "direction")
    assert m.share_shown < 0.002
    ok = ~np.isnan(m.average)
    assert np.mean(m.average[ok] > m.average_hi[ok]) < 0.15


def test_direction_map_localises_a_planted_burst():
    burst = np.zeros(N)
    burst[N - 70 : N - 55] = 0.6  # sessions 50 to 64 of the window
    _, x = returns(seed=11, momentum=burst)
    m = W.wavelet_map(x[-WIN:], "direction")
    assert m.share_shown > 0.004
    session = np.nonzero(m.shown)[1] // C.BUCKETS
    assert np.mean((session >= 40) & (session < 75)) > 0.8


def test_magnitude_map_finds_volatility_structure():
    _, x = returns(seed=11)
    m = W.wavelet_map(x[-WIN:], "magnitude")
    assert m.share_shown > 0.01
    assert m.masked[-1].mean() > m.masked[0].mean()  # long scales lose more to the edges


def test_cross_scale_link():
    raw, x = returns(seed=11)
    cs = W.cross_scale(raw[500:], x[500:], n_shift=500)
    assert np.all(cs.magnitude > 0.4) and np.all(cs.magnitude_p < 0.01)   # volatility clusters
    assert np.all(cs.direction_p > 0.01)                                   # direction does not
    raw, x = returns(seed=11, trend=0.3)
    cs = W.cross_scale(raw[500:], x[500:], n_shift=500)
    assert cs.direction[-1] > 0 and cs.direction_p[-1] < 0.05              # a planted trend is found


def test_diagnostics_page_builds(tmp_path):
    case = viz.build_diagnostic_case("Random walk", "test", n=1400, train=400, seed=11)
    rows = case["maps"]["direction"]["rows"]
    assert len(rows) == 40 and len(rows[0]) == WIN * C.BUCKETS // 3
    assert set("".join(rows)) <= set("0123456789m")
    html = viz.write_diagnostics_html([case], tmp_path / "d.html").read_text()
    assert "/*DATA*/null" not in html and "Simulated data, not NQ" in html and "https://" not in html
