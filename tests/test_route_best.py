"""route_best picks among the parallel Freerouting variants (no Freerouting needed: route/emc mocked)."""
from pathlib import Path

from hardforge.route import emc, freeroute


def _fake(monkeypatch, results, emc_fail):
    def route(pcb_in, out, fab, keepouts, work=None, **v):
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(str(v["k"]))
        return {**results[v["k"]], "pcb": str(out), "stages": [{"vias": results[v["k"]]["vias"]}]}
    calls = []

    def check(pcb, critical, keepouts=None, **kw):
        k = int(Path(pcb).read_text())
        calls.append(k)
        return {"checks": [{"ok": False}] * emc_fail[k] + [{"ok": True}]}
    monkeypatch.setattr(freeroute, "route", route)
    monkeypatch.setattr(emc, "check", check)
    return calls


def test_emc_breaks_a_copper_tie(monkeypatch, tmp_path):
    calls = _fake(monkeypatch, {0: {"unconnected": 1, "errors": 0, "vias": 30},
                                1: {"unconnected": 1, "errors": 0, "vias": 10}}, {0: 0, 1: 1})
    rep = freeroute.route_best(tmp_path / "in.kicad_pcb", tmp_path / "o.kicad_pcb", {},
                               variants=({"k": 0}, {"k": 1}))
    assert rep["variant"] == {"k": 0} and sorted(calls) == [0, 1]       # fewer EMC failures beats fewer vias
    assert [v["emc_failed"] for v in rep["variants"]] == [0, 1]


def test_no_emc_without_a_tie(monkeypatch, tmp_path):
    calls = _fake(monkeypatch, {0: {"unconnected": 2, "errors": 0, "vias": 5},
                                1: {"unconnected": 1, "errors": 0, "vias": 50}}, {0: 0, 1: 3})
    rep = freeroute.route_best(tmp_path / "in.kicad_pcb", tmp_path / "o.kicad_pcb", {},
                               variants=({"k": 0}, {"k": 1}))
    assert rep["variant"] == {"k": 1} and calls == []
