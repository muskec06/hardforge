"""Regression bench: summary over runs and the verdict against a baseline (no routing here)."""
from hardforge.place import bench


def _runs(opens, emc=11, secs=600):
    return [{"open": o, "errors": 0, "emc": [emc, 11], "seconds": secs, "cost": 900, "hpwl": 700, "rudy": 1.5}
            for o in opens]


def test_summary_mean_min_max_and_clean():
    s = bench.summarize(_runs([0, 2, 4]))
    assert s["open"] == {"mean": 2, "min": 0, "max": 4} and s["clean"] == 1 and s["emc_passed"]["mean"] == 11


def test_compare_worse_better_same():
    base = {"g": bench.summarize(_runs([1, 2])), "d": bench.summarize(_runs([2, 2])), "b": bench.summarize(_runs([1, 1]))}
    cur = {"g": bench.summarize(_runs([3, 4])), "d": bench.summarize(_runs([0, 1])), "b": bench.summarize(_runs([1, 2])),
           "n": bench.summarize(_runs([1]))}
    c = bench.compare(cur, base)
    assert c["g"]["verdict"] == "worse" and c["d"]["verdict"] == "better" and c["b"]["verdict"] == "same"
    assert c["n"]["verdict"] == "new"


def test_compare_flags_drc_errors_emc_and_time():
    base = {"g": bench.summarize(_runs([1, 1]))}
    bad = _runs([1, 1], emc=9, secs=900)
    bad[0]["errors"] = 2
    why = bench.compare({"g": bench.summarize(bad)}, base)["g"]["why"]
    assert any("DRC" in w for w in why) and any("EMC" in w for w in why) and any("time" in w for w in why)


def test_suite_lists_the_reference_boards():
    s = bench.load_suite()
    assert {"gateway", "datalogger", "bm1"} <= set(s["designs"]) and s["runs"] >= 2
    assert all((bench.ROOT / p).exists() for p in s["designs"].values())


def test_compare_placement_proxy():
    base = {"g": bench.summarize([{"cost": 900, "hpwl": 700, "seconds": 50}])}
    cur = {"g": bench.summarize([{"cost": 990, "hpwl": 700, "seconds": 50}])}
    assert bench.compare(cur, base)["g"]["verdict"] == "worse"
