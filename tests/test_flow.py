"""The pcb flow: status contract and the routability repair loop."""
import pytest

from hardforge.eda import kicad_cli
from hardforge.eda.kicad_lib import footprint_dir
from hardforge.eda.pcb_preview import read_board
from hardforge.place import flow
from hardforge.route import grid

needs_lib = pytest.mark.skipif(footprint_dir() is None, reason="KiCad footprint library not installed")
BM1 = "examples/bm1_esp32s3_can/design/bm1.design.yaml"


def test_invalid_rules_stop_before_placement(tmp_path):
    rep = flow.run(BM1, out_dir=tmp_path, size=(40, 30), verify=False, route_check=False)
    assert rep["status"] == "invalid" and rep["stage"] == "spec"
    assert any("BOARD_AREA" in s for s in rep["suggestions"])
    assert not (tmp_path / "bm1_esp32s3_can.kicad_pcb").exists()


@pytest.mark.slow
@needs_lib
def test_repair_inflates_congested_parts_and_keeps_only_improvements(tmp_path, monkeypatch):
    real = grid.check
    calls = []

    def fake(pcb, fab, keepouts=None, max_iter=20):
        r = real(pcb, fab, keepouts, max_iter)
        calls.append(r)
        if len(calls) == 1:          # pretend the first placement is congested around the USB bridge
            u3 = next(f for f in read_board(pcb)["footprints"] if f["ref"] == "U3")
            r.failed = ["UART_TX: U3.21→R7.1"]
            r.overflow_cells = 5
            r.hot_cells = [(u3["x"], u3["y"])]
        return r

    monkeypatch.setattr(grid, "check", fake)
    rep = flow.run(BM1, out_dir=tmp_path, verify=False,
                   rules=[{"type": "edge", "part": "usb.J", "side": "left", "rot": 90}])
    rp = rep["auto_repairs"]
    assert rp and rp[0]["kept"] and "U3" in rp[0]["inflated"]
    assert rp[0]["before"] == {"failed": 1, "overflow": 5} and rp[0]["after"]["failed"] == 0
    assert rep["route_check"]["failed"] == []
    # the dropped proposal makes the run need attention, with the reason
    assert rep["status"] in ("needs_attention", "failed")
    assert any("LLM_COORDS" in s for s in rep["suggestions"])


@pytest.mark.slow
@needs_lib
def test_eco_moves_only_the_neighbourhood(tmp_path):
    full = flow.run(BM1, out_dir=tmp_path, verify=False)
    assert full["fits"] and full["mode"] == "full"
    rep = flow.run(BM1, out_dir=tmp_path, verify=False, changed=[],
                   rules=[{"type": "region", "parts": ["led.D", "led.R"], "frac": [0, 0.5, 0.5, 1]}])
    e = rep["eco"]
    assert rep["mode"] == "eco" and e["changed"] == ["D5", "R12"] and e["fallback_to_full"] is None
    assert len(e["moved"]) <= 16 and {"U2", "J1", "J2"}.isdisjoint(e["moved"])
    region = [c for c in rep["review"]["checks"] if c["code"] == "REGION"]
    assert region and region[0]["ok"]


def test_eco_needs_a_previous_board(tmp_path):
    rep = flow.run(BM1, out_dir=tmp_path, verify=False, changed=["J2"])
    assert rep["status"] == "invalid" and rep["stage"] == "eco"
