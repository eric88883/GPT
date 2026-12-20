"""The session view builds, and its snapshots are internally consistent."""

import json

import pytest

from itpe import config as C, viz


@pytest.fixture(scope="module")
def case():
    return viz.build_case("Random walk", "test", seed=11, momentum=0.0, train=700, n=1400)


def test_case_structure(case):
    assert len(case["snaps"]) == C.BUCKETS and len(case["path"]) == C.MINUTES + 1
    assert len(case["shapes"]) == 4 and all(len(s) == C.BUCKETS for s in case["shapes"])
    for b, snap in enumerate(case["snaps"]):
        rem = C.BUCKETS - b
        assert snap["minute"] == b * C.BUCKET_MINUTES
        assert len(snap["expected"]) == rem and len(snap["b90"][0]) == rem
        assert all(lo <= mid <= hi for lo, mid, hi in zip(snap["b90"][0], snap["expected"], snap["b90"][1]))
        assert {t["name"] for t in snap["targets"]} == {"Overnight high", "Overnight low"}
        for t in snap["targets"]:
            if t["touched"] is None:
                assert 0 <= t["p60"] <= t["pclose"] <= 1
                if t["pclose"] < 0.05:
                    assert t["path"] is None
        if snap["first"]:
            assert sum(snap["first"].values()) == pytest.approx(1.0, abs=0.01)


def test_touched_levels_stay_touched(case):
    seen = set()
    for snap in case["snaps"]:
        now = {t["name"] for t in snap["targets"] if t["touched"]}
        assert seen <= now
        seen = now
    assert seen  # the chosen session touches a level


def test_random_walk_case_never_leans(case):
    assert case["validation"]["is_baseline"] and not case["validation"]["tier_b"]
    assert all(s["lean"]["decision"] == "no edge" for s in case["snaps"])


def test_html_is_self_contained(case, tmp_path):
    out = viz.write_html([case], tmp_path / "view.html")
    html = out.read_text()
    assert "/*DATA*/null" not in html and "Simulated data, not NQ" in html
    assert "http://" not in html.replace("http://www.w3.org/2000/svg", "") and "https://" not in html
    payload = html.split("const DATA = ", 1)[1].split(";\nconst NS", 1)[0]
    assert json.loads(payload)["buckets"] == C.BUCKETS


def test_calibration_data_is_present(case):
    c = case["validation"]["calib"]
    assert c["source"] == "baseline formula" and len(c["bins"]) >= 5
    assert all(0 <= b["stated"] <= 1 and 0 <= b["true"] <= 1 and b["n"] >= 50 for b in c["bins"])
    assert c["max_gap"] < 8


def test_inputs_for_the_in_page_trade_check(case):
    # The page runs the baseline itself for a user's target and stop, from these inputs.
    assert len(case["profile"]) == C.MINUTES and sum(case["profile"]) == pytest.approx(1.0, abs=1e-3)
    assert 0 < case["v"] < 0.1
    assert all(len(s["mult"]) == 2 and s["mult"][1] > 0 for s in case["snaps"])
    sds = [s["mult"][1] for s in case["snaps"]]
    assert sds[-1] < sds[0]  # the volatility estimate tightens as the session goes on
