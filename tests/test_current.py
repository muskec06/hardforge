"""M3.4 current-based track widths: block currents → net currents → net classes."""
import pytest

from hardforge.circuit.compiler import Design, _amps, compile_design
from hardforge.eda.kicad_lib import footprint_dir

BM1 = "examples/bm1_esp32s3_can/design/bm1.design.yaml"


def test_amps_parses_units_and_arithmetic():
    assert _amps("500mA") == 0.5 and _amps("2") == 2.0 and _amps("1e-3") == 0.001
    assert _amps("1*3.3/(6*0.85)") == pytest.approx(0.647, abs=1e-3)
    assert _amps("500m*2") == 1.0
    with pytest.raises(ValueError):
        _amps("__import__('os')")


def test_block_currents_reach_top_level_nets():
    cur = compile_design(BM1).net_currents
    assert cur["+3V3"] == 1.0                         # buck iout (ESP32 0.5 A is lower)
    assert cur["VIN_PROT"] == pytest.approx(0.647, abs=1e-3)   # buck input at 6 V, 85 %
    assert cur["VBUS"] == 0.5 and "GND" not in cur


@pytest.mark.skipif(not footprint_dir(), reason="KiCad footprints not installed")
def test_high_current_net_gets_its_own_class():
    from hardforge.eda.kicad_pcb import PcbWriter
    d = Design.load(BM1)
    d.blocks["usb"].params["i_vbus"] = "3A"
    w = PcbWriter(compile_design(d), size=(50, 35), fab="jlcpcb_2layer")
    cc = w.current_classes()
    assert cc["VBUS"]["class"] == "HF_I1.40" and cc["VBUS"]["need_mm"] == 1.4
    assert cc["+3V3"]["class"] == "Power" and cc["+3V3"]["need_mm"] == 0.35  # IPC-2221 0.302 mm rounded up; Power's 0.5 mm already covers 1 A
    ns = w.project()["net_settings"]
    assert ns["netclass_patterns"][0] == {"netclass": "HF_I1.40", "pattern": "VBUS"}   # ahead of Power's VBUS
    hf = next(c for c in ns["classes"] if c["name"] == "HF_I1.40")
    assert hf["track_width"] == 1.4 and hf["priority"] < next(c for c in ns["classes"] if c["name"] == "Power")["priority"]
