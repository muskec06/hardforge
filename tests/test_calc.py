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


def test_boost_stage_tlv61070a_datasheet_example():
    # TLV61070A §7.2: Li-ion (2.7–4.35 V) → 5 V, 1 A, 2.2 µH, 1 MHz, η 90 %
    r = calc.run("boost.stage", {"vin_min": 2.7, "vin_max": 4.35, "vout": 5, "iout": 1, "fsw": "1M", "l": "2.2u",
                            "i_valley_lim": 2.5, "eff": 0.9, "l_tol": 0})
    assert abs(r["i_in"] - 5 / (2.7 * 0.9)) < 1e-9 and abs(r["duty"] - (1 - 2.7 * 0.9 / 5)) < 1e-9
    assert r["i_valley"] < 2.5 and r["warnings"] == []


def test_boost_stage_flags_valley_limit_and_pass_through():
    r = calc.run("boost.stage", {"vin_min": 2.7, "vin_max": 5.2, "vout": 5, "iout": 1.5, "fsw": "1M", "l": "2.2u",
                            "i_valley_lim": 2.5})
    assert any("valley" in w for w in r["warnings"]) and any("passes the input" in w for w in r["warnings"])


def test_buck_ripple_is_judged_against_the_rating_at_light_load():
    # LMR36510 (1 A) at 0.3 A: the datasheet 22 µH is right (PFM below); 68 µH is the mistake
    args = {"vin_min": 18, "vin_max": 30, "vout": 3.3, "iout": 0.3, "fsw": "400k", "cout": "30u", "i_rated": 1}
    assert calc.run("buck.stage", {**args, "l": "22u"})["warnings"] == []
    assert any("PFM" in w for w in calc.run("buck.stage", {**args, "l": "68u"})["warnings"])
    assert calc.run("buck.inductor", {"vin_max": 30, "vout": 3.3, "iout": 0.3, "fsw": "400k", "ripple": 0.4,
                                      "i_rated": 1})["l_std"] == pytest.approx(22e-6)


def test_fuse_select_derates_and_warns_above_the_block_limit():
    assert calc.run("fuse.select", {"i_max": 0.35})["fuse"] == 0.5          # BM1 keeps its 500 mA fuse
    r = calc.run("fuse.select", {"i_max": 1.5, "i_limit": 2})
    assert r["fuse"] == 2.0 and r["warnings"] == []
    assert "limit" in calc.run("fuse.select", {"i_max": 2.5, "i_limit": 2})["warnings"][0]


def test_efuse_tps2660_matches_the_datasheet_design():
    r = calc.run("efuse.tps2660", {"i_lim": 1, "v_uv": 18, "v_ov": 30})
    assert r["r_ilim"] == 11.8e3 and r["r_ov"] == pytest.approx(30.1e3) and r["warnings"] == []
    assert abs(r["v_uv_actual"] - 18) < 0.2 and abs(r["v_ov_actual"] - 30) < 0.5
    assert calc.run("efuse.tps2660", {"i_lim": 3, "v_uv": 18, "v_ov": 30})["warnings"]


def test_lm5164_cot_matches_the_datasheet_design():
    r = calc.run("buck.cot_lm5164", {"vout": 12, "vin_min": 24, "vin_nom": 48, "vin_max": 100, "fsw": 300e3,
                                     "rfbt": 453e3, "rfbb": 49.9e3})
    assert (r["rron"], r["ra"]) == (100e3, 453e3) and r["cb"] == pytest.approx(56e-12)   # SNVSAU4D Table 7-1
    assert r["ca_min"] == pytest.approx(742e-12, rel=0.01) and r["warnings"] == []
    hot = calc.run("buck.cot_lm5164", {"vout": 3.3, "vin_min": 18, "vin_nom": 24, "vin_max": 100, "fsw": 1e6,
                                       "rfbt": 453e3, "rfbb": 261e3})
    assert any("on-time" in w for w in hot["warnings"])                  # 33 ns at 100 V: lower FSW


def test_fuse_select_names_the_bigger_pass_fet():
    w = calc.run("fuse.select", {"i_max": 2.3, "part": "DMN6140L"})["warnings"]
    assert w and "NTMFS016N06" in w[0]
    assert calc.run("fuse.select", {"i_max": 2.3, "part": "NTMFS016N06"})["warnings"] == []


def test_buck_stage_flags_input_outside_converter_range():
    from hardforge.calc import buck
    ok = buck.stage(4.5, 5.5, 3.3, 0.5, 1.1e6, 4.7e-6, 30e-6, i_rated=2, ic_vin_min=3.8, ic_vin_max=32)
    low = buck.stage(3.5, 5.5, 3.3, 0.5, 1.1e6, 4.7e-6, 30e-6, i_rated=2, ic_vin_min=3.8, ic_vin_max=32)
    assert not any("range" in w for w in ok["warnings"])
    assert any("outside the converter's 3.8–32 V range" in w for w in low["warnings"])


def test_shunt_falls_back_to_lower_pga_range():
    from hardforge.calc import power
    r = power.shunt(2.3, ranges="0.16,0.08,0.04")
    assert r["v_shunt_fs"] == 0.16 and r["p_shunt"] < 0.5 and not r["warnings"]
    assert power.shunt(1.0, ranges="0.16")["v_shunt_fs"] == 0.32          # no fallback when 320 mV fits
    assert power.shunt(2.3)["warnings"]                                    # no ranges: still warns


def test_buckboost_tps6300x_peak_current():
    from hardforge.calc import power
    r = power.buckboost_tps6300x(3.0, 5.25, 3.3, 0.5)
    assert 0.6 < r["i_peak"] < 0.7 and not r["warnings"]
    assert any("800 mA boost" in w for w in power.buckboost_tps6300x(3.0, 5.25, 3.3, 1.0)["warnings"])
    assert any("1.8–5.5 V" in w for w in power.buckboost_tps6300x(3.0, 12, 3.3, 0.5)["warnings"])
