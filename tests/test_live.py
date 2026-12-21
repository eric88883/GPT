"""Live mode on small Sierra files written for the test."""

import datetime as dt

import numpy as np
import pytest

from itpe import config as C, live, sierra, sim


@pytest.fixture(scope="module")
def data_dir(tmp_path_factory):
    d = tmp_path_factory.mktemp("scid")
    s = sim.simulate(70, seed=5)
    rec, day, days = [], dt.date(2026, 1, 5), []
    for i in range(s.n):
        while day.weekday() >= 5:
            day += dt.timedelta(days=1)
        o = sierra.session_open_minute(day)
        lo, hi = np.exp(s.on_low[i]), np.exp(s.on_high[i])
        for k in range(-C.OVERNIGHT_MINUTES, 0, 30):
            px = hi if k == -510 else (lo if k == -300 else np.exp(s.logp[i, 0]))
            rec.append(((o + k) * sierra.US_PER_MIN, 0, px, px, px, 1, 5, 1, 0))
        for k in range(C.MINUTES):
            px = np.exp(s.logp[i, k + 1])
            rec.append(((o + k) * sierra.US_PER_MIN + 30_000_000, 0, px, px, px, 1, 3, 1, 0))
        days.append(day)
        day += dt.timedelta(days=1)
    header = b"SCID" + (56).to_bytes(4, "little") + (40).to_bytes(4, "little") + (1).to_bytes(2, "little") + bytes(42)
    with open(d / "NQH26-CME.scid", "wb") as fh:
        fh.write(header)
        np.array(rec, dtype=sierra.RECORD).tofile(fh)
    return d, days, s


def test_trading_day_rolls_at_the_evening_open():
    assert live.trading_day(dt.datetime(2026, 3, 10, 9, 0)) == dt.date(2026, 3, 10)
    assert live.trading_day(dt.datetime(2026, 3, 10, 15, 0)) == dt.date(2026, 3, 11)
    assert live.trading_day(dt.datetime(2026, 3, 13, 16, 0)) == dt.date(2026, 3, 16)   # Friday evening is Monday's session
    assert live.trading_day(dt.datetime(2026, 3, 14, 10, 0)) == dt.date(2026, 3, 16)   # Saturday


def test_tail_reader_matches_the_full_reader(data_dir):
    d, days, _ = data_dir
    full = sierra.read_minute_bars(d / "NQH26-CME.scid")
    start = sierra.session_open_minute(days[-1]) - C.OVERNIGHT_MINUTES
    tail = sierra.read_minute_bars(d / "NQH26-CME.scid", since_minute=start)
    k = int(np.searchsorted(full.minute, start))
    assert np.array_equal(tail.minute, full.minute[k:]) and np.allclose(tail.close, full.close[k:])


def test_live_sees_only_the_past(data_dir):
    d, days, s = data_dir
    day = days[-1]
    now = dt.datetime.combine(day, dt.time(9, 42))
    today = live.read_today(d, day, now)
    assert today.minute == 192 and len(today.logp) == 193
    assert np.exp(today.logp[-1]) == pytest.approx(np.exp(s.logp[-1, 192]))     # the 09:41 minute's close
    assert np.exp(today.on_high) == pytest.approx(np.exp(s.on_high[-1]))
    h = live.build_history(d, day, log=lambda *_: None)
    assert h.last_day == days[-2] and h.day == day                               # today is never in its own history
    payload = live.build_payload(h, today, now, None, 30)
    case = payload["cases"][0]
    assert [x["minute"] for x in case["snaps"]] == list(range(0, 181, 15)) + [192]
    last = case["snaps"][-1]
    assert last["fut"][0] == 195 and last["fut"][-1] == C.MINUTES and len(last["expected"]) == len(last["fut"])
    assert last["p_now"] == 0.5 and last["lean"]["decision"] == "no edge"
    assert len(case["path"]) == 193 and len(last["scale"]) == len(case["pool"])
    names = {t["name"] for t in last["targets"]}
    assert {"Overnight high", "Overnight low", "Prior cash high", "5-day POC"} <= names
    for t in last["targets"]:
        if t["touched"] is None:
            assert 0 <= t["p60"] <= t["pclose"] <= 1
    html = live.render(payload)
    assert "Live NQ data" in html and "/*DATA*/null" not in html


def test_before_the_open_and_after_the_close(data_dir):
    d, days, _ = data_dir
    day = days[-1]
    early = live.read_today(d, day, dt.datetime.combine(day, dt.time(5, 0)))
    assert early.minute == 0 and len(early.logp) == 1
    late = live.read_today(d, day, dt.datetime.combine(day, dt.time(14, 30)))
    assert late.minute == C.MINUTES
    h = live.build_history(d, day, log=lambda *_: None)
    payload = live.build_payload(h, late, dt.datetime.combine(day, dt.time(14, 30)), None, 30)
    assert "Session closed" in payload["cases"][0]["note"] and len(payload["cases"][0]["snaps"]) == C.BUCKETS
    page = live.waiting_page("waiting", ["x"], dt.datetime.combine(day, dt.time(5, 0)), 30)
    assert 'http-equiv="refresh"' in page
