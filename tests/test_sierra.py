"""The Sierra reader, on small .scid files written for the test."""

import datetime as dt

import numpy as np
import pytest

from itpe import calibration, config as C, paths, sierra


def write_scid(path, day_prices, scale=1.0):
    """Write one tick per minute across overnight and session for each (day, base price)."""
    rec = []
    for day, base in day_prices:
        o = sierra.session_open_minute(day)
        for k in range(-C.OVERNIGHT_MINUTES, C.MINUTES):
            px = base + 0.25 * k + (100.0 if k == -100 else 0.0)   # overnight high spike 100 minutes before the open
            t = (o + k) * sierra.US_PER_MIN + 5_000_000
            rec.append((t, 0.0, px * scale + 0.25, px * scale - 0.25, px * scale, 1, 2, 1, 1))
    arr = np.array(rec, dtype=sierra.RECORD)
    header = b"SCID" + (56).to_bytes(4, "little") + (40).to_bytes(4, "little") + (1).to_bytes(2, "little") + bytes(42)
    with open(path, "wb") as fh:
        fh.write(header)
        arr.tofile(fh)


def test_pacific_offset_follows_daylight_time():
    assert sierra.pacific_utc_offset_hours(dt.date(2026, 7, 1)) == -7
    assert sierra.pacific_utc_offset_hours(dt.date(2026, 12, 15)) == -8
    assert sierra.pacific_utc_offset_hours(dt.date(2026, 3, 8)) == -7    # second Sunday of March
    assert sierra.pacific_utc_offset_hours(dt.date(2026, 11, 1)) == -8   # first Sunday of November
    # 06:30 Pacific is 13:30 UTC in summer and 14:30 UTC in winter.
    assert sierra.session_open_minute(dt.date(2026, 7, 1)) % 1440 == 13 * 60 + 30
    assert sierra.session_open_minute(dt.date(2026, 12, 15)) % 1440 == 14 * 60 + 30


def test_reader_builds_sessions(tmp_path):
    days = [(dt.date(2026, 7, 1), 20000.0), (dt.date(2026, 7, 2), 20100.0)]
    write_scid(tmp_path / "NQU26-CME.scid", days)
    real = sierra.build([tmp_path / "NQU26-CME.scid"], log=lambda *_: None)
    s = real.sessions
    assert real.days == [d for d, _ in days] and s.logp.shape == (2, C.MINUTES + 1)
    assert np.exp(s.logp[0, 0]) == pytest.approx(20000.0)                      # the 06:30 open
    assert np.exp(s.logp[0, -1]) == pytest.approx(20000.0 + 0.25 * 449)         # the last minute's close
    assert np.exp(s.on_high[0]) == pytest.approx(20000.0 - 25 + 100.0)            # the planted overnight spike
    assert np.exp(s.on_low[0]) == pytest.approx(20000.0 - 0.25 * C.OVERNIGHT_MINUTES)
    assert s.high.shape == (2, C.MINUTES) and np.all(s.high >= s.low)


def test_scaled_symbol_format_and_volume_choice(tmp_path):
    day = dt.date(2026, 7, 1)
    write_scid(tmp_path / "NQU26-CME.scid", [(day, 20000.0)])
    write_scid(tmp_path / "NQU26_FUT_CME.scid", [(day, 20000.0)], scale=100.0)
    bars = sierra.read_minute_bars(tmp_path / "NQU26_FUT_CME.scid")
    assert bars.scale == 100.0 and bars.close[0] < 30000
    real = sierra.build(sorted(tmp_path.glob("*.scid")), log=lambda *_: None)
    assert len(real.days) == 1                                                  # one session per date, not two
    assert np.exp(real.sessions.logp[0, 0]) == pytest.approx(20000.0)


def test_short_sessions_are_skipped_and_reported(tmp_path):
    day = dt.date(2026, 7, 3)
    o = sierra.session_open_minute(day)
    rec = [((o + k) * sierra.US_PER_MIN, 0.0, 1.0, 1.0, 20000.0, 1, 1, 1, 0) for k in range(-200, 200)]
    header = b"SCID" + (56).to_bytes(4, "little") + (40).to_bytes(4, "little") + (1).to_bytes(2, "little") + bytes(42)
    with open(tmp_path / "NQU26-CME.scid", "wb") as fh:
        fh.write(header)
        np.array(rec, dtype=sierra.RECORD).tofile(fh)
    real_bars = sierra.read_minute_bars(tmp_path / "NQU26-CME.scid")
    got, skipped = sierra.sessions_from_bars(real_bars)
    assert got == [] and skipped and "minutes traded" in skipped[0][1]


def test_save_and_load_round_trip(tmp_path):
    write_scid(tmp_path / "NQU26-CME.scid", [(dt.date(2026, 7, 1), 20000.0)])
    real = sierra.build([tmp_path / "NQU26-CME.scid"], log=lambda *_: None)
    sierra.save(real, tmp_path / "s.npz")
    back = sierra.load(tmp_path / "s.npz")
    assert back.days == real.days and np.allclose(back.sessions.high, real.sessions.high)


def test_calibration_reads_touches_from_highs_and_lows():
    from itpe import sim
    s = sim.simulate(400, seed=3)
    # Give the simulated sessions highs and lows a little outside the closes.
    s.high, s.low = s.logp[:, 1:] + 0.0004, s.logp[:, 1:] - 0.0004
    rv = paths.realized_vol(s)
    v = paths.vol_forecast(rv)
    w = paths.fit_profile(s)
    err = paths.fit_vol_error(rv, v)
    p1, o1, _ = calibration.collect(s, v, w, err, refresh_minutes=(60,))
    s.high = s.low = None
    p2, o2, _ = calibration.collect(s, v, w, err, refresh_minutes=(60,))
    assert len(p1) < len(p2)            # wider extremes mean more levels already touched by 07:30
    assert o1.mean() > 0 and o2.mean() > 0
    ov = paths.fit_overnight_vol(s, rv, v)
    assert ov.b > 0                      # in the simulator a wide overnight range means an active day
    errs = ov.errors(s, np.nan_to_num(v, nan=1.0))
    p3, _, _ = calibration.collect(s, v, w, errs, refresh_minutes=(60,))
    assert len(p3) == len(p2)


def test_contract_code_ignores_symbol_format():
    assert sierra.contract_code("NQZ26-CME.scid") == sierra.contract_code("NQZ6.CME.scid") == sierra.contract_code("NQZ26_FUT_CME.scid") == "Z26"
    assert sierra.contract_code("NQH27-CME.scid") == "H27" and sierra.contract_code("ES.scid") is None


def test_value_area():
    counts = np.array([1.0, 2, 10, 30, 12, 3, 1, 1])     # busiest row is index 3
    poc, vah, val = sierra.value_area(20000, counts)
    assert poc == pytest.approx(20003 + 0.375)
    held = counts[3:5].sum() / counts.sum()               # rows 3 and 4 hold exactly 70 percent
    assert held >= 0.70 and vah == pytest.approx(20004.75) and val == pytest.approx(20003.0)


def test_levels_from_prior_sessions(tmp_path):
    days = [(dt.date(2026, 7, d), 20000.0 + 10 * i) for i, d in enumerate((6, 7, 8, 9, 10, 13, 14))]
    write_scid(tmp_path / "NQU26-CME.scid", days)
    real = sierra.build([tmp_path / "NQU26-CME.scid"], log=lambda *_: None)
    lv = real.sessions.levels
    assert set(lv) == {"Prior cash high", "Prior cash low", "Prior cash close", "5-day POC", "5-day VAH", "5-day VAL"}
    assert np.isnan(lv["Prior cash high"][0]) and np.isnan(lv["5-day POC"][4])     # not enough history yet
    # Second session: the prior cash session ran from its open at base to minute 389.
    assert np.exp(lv["Prior cash low"][1]) == pytest.approx(20000.0)
    assert np.exp(lv["Prior cash close"][1]) == pytest.approx(20000.0 + 0.25 * 389)
    assert np.exp(lv["Prior cash high"][1]) == pytest.approx(20000.0 + 0.25 * 389)
    # From the sixth session on there are five completed sessions behind it.
    poc, vah, val = (np.exp(lv[k][5]) for k in ("5-day POC", "5-day VAH", "5-day VAL"))
    assert val < poc < vah and 19700 < val and vah < 20200
    assert set(real.sessions.all_levels()) == {"Overnight high", "Overnight low"} | set(lv)
    sierra.save(real, tmp_path / "s.npz")
    assert np.allclose(sierra.load(tmp_path / "s.npz").sessions.levels["5-day POC"], lv["5-day POC"], equal_nan=True)


def test_all_level_calibration_cases(tmp_path):
    from itpe import empirical, sim
    s = sim.simulate(260, seed=4)
    v = paths.vol_forecast(paths.realized_vol(s))
    w = paths.fit_profile(s)
    prior_close = np.concatenate([[np.nan], s.logp[:-1, 390]])
    s.levels = {"Prior cash close": prior_close}
    pool = empirical.fit(s.slice(0, 200), v[:200], w)
    p, o, n, names = empirical.collect(pool, s.slice(200), v[200:], all_levels=True, with_names=True)
    assert set(names) == {"Overnight high", "Overnight low", "Prior cash close"}
    assert len(p) == len(o) == len(names) and np.all((p >= 0) & (p <= 1))
    p2, _, _ = empirical.collect(pool, s.slice(200), v[200:])
    assert len(p2) == int(np.isin(names, ["Overnight high", "Overnight low"]).sum())
