import pytest

from hardforge import calc
from hardforge.calc import buck, led, trace
from hardforge.calc.units import parse_value, snap, fmt_value
from hardforge.circuit.compiler import Compiler, Design


@pytest.mark.parametrize("text,val", [("43.2k", 43200), ("22uH", 22e-6), ("10uF/50V", 10e-6),
                                      ("4k7", 4700), ("1R0", 1.0), ("400kHz", 400e3), ("2m", 2e-3), (3.3, 3.3)])
def test_parse_value(text, val):
    assert parse_value(text) == pytest.approx(val)


def test_snap_and_format():
    assert snap(43478, "E96") == pytest.approx(43200)
    assert snap(18.2e-6, "E6", "up") == pytest.approx(22e-6)
    assert snap(650, "E24", "up") == pytest.approx(680)
    assert fmt_value(4700, "Ω") == "4.7kΩ"


def test_lmr36510_datasheet_values():
    # TI LMR36510 datasheet example: 3.3 V out with RFBT 100k -> RFBB 43.2k, 22 uH at 400 kHz
    fb = buck.feedback(3.3, 1.0, 100e3)
    assert fb["rfbb"] == pytest.approx(43.2e3)
    assert fb["vout_actual"] == pytest.approx(3.315, abs=0.002)
    ind = buck.inductor(28, 3.3, 1.0, 400e3, 0.4)
    assert ind["l_min"] < 22e-6 and ind["l_std"] == pytest.approx(22e-6)


def test_buck_stage_flags_small_inductor():
    res = buck.stage(6, 28, 3.3, 1.0, 400e3, 4.7e-6, 30e-6)
    assert any("ripple" in w for w in res["warnings"])


def test_trace_width_ipc2221():
    # widely published IPC-2221 values: 1 A, 10 °C, 1 oz outer ≈ 0.30 mm (12 mil)
    assert trace.width(1.0)["width_mm"] == pytest.approx(0.30, rel=0.05)
    assert trace.width(1.0, layer="inner")["width_mm"] > trace.width(1.0)["width_mm"] * 2
    assert trace.current_for(trace.width(2.0)["width_calc_mm"]) == pytest.approx(2.0, rel=1e-6)


def test_led():
    r = led.resistor(3.3, 2.0, 2e-3)
    assert r["r"] == pytest.approx(680) and r["i"] <= 2e-3
    assert led.current(5, 2, 100)["warnings"]


def _bm1(**buck_params):
    d = Design.load("examples/bm1_esp32s3_can/design/bm1.design.yaml")
    d.blocks["buck"].params.update(buck_params)
    return Compiler().compile(d)


def test_compile_fills_auto_params():
    cd = _bm1()
    assert cd.ok and not cd.issues
    rfbb = next(p for p in cd.parts.values() if p.instance == "buck" and p.key == "RFBB")
    assert rfbb.value == "43.2k"
    assert [r["fn"] for r in cd.calcs["buck"]][0] == "buck.feedback"


def test_compile_vout_retarget_and_override_check():
    cd = _bm1(vout=5)
    rfbb = next(p for p in cd.parts.values() if p.instance == "buck" and p.key == "RFBB")
    assert rfbb.value == "24.9k"
    cd = _bm1(rfbb="30k")                       # hand override that misses 3.3 V
    assert any("feedback divider" in i.message for i in cd.issues if i.severity == "warning")


def test_cli_calc(capsys):
    from hardforge.cli import main
    assert main(["calc", "trace.width", "current=1"]) == 0
    assert "width_mm" in capsys.readouterr().out
    assert main(["calc", "trace.width", "current"]) == 2
