import json

from hardforge.circuit.compiler import Compiler, Design
from hardforge.place import spec as P

BM1 = "examples/bm1_esp32s3_can/design/bm1.design.yaml"


def _cd():
    return Compiler().compile(Design.load(BM1))


def test_block_and_derived_rules_validate_clean():
    cd = _cd()
    sp = P.build_spec(cd, (50, 35))
    assert P.validate(sp, cd) == []
    by_src = {r["source"].split(":")[0] for r in sp["rules"]}
    assert by_src == {"block", "derived"}
    derived = {r["part"]: r["target"] for r in sp["rules"] if r["source"] == "derived" and r["type"] == "near"}
    # same-block power pins only: CP2104 VIO, second buck input cap, ESP32 bulk cap
    assert derived == {"C12": {"ref": "U3", "pin": "5"}, "C2": {"ref": "U1", "pin": "2"},
                       "C8": {"ref": "U2", "pin": "2"}}
    pairs = {tuple(r["nets"]) for r in sp["rules"] if r["type"] == "diff_pair"}
    assert pairs == {("USB_DP", "USB_DN"), ("CANH", "CANL")}
    assert {n["name"]: n["weight"] for n in sp["nets"]}["USB_DP"] == 3.0


def test_llm_hallucinations_are_rejected():
    cd = _cd()
    sp = P.build_spec(cd)
    n0 = len(sp["rules"])
    proposed = [
        {"type": "near", "part": "C9", "target": {"ref": "U2", "pin": "VDD5"}, "dmax": 2},     # no such pin
        {"type": "near", "part": "C14", "target": {"ref": "U2", "pin": "3V3"}, "dmax": 2},     # cap taken by U4
        {"type": "near", "part": "C99", "target": {"ref": "U2", "pin": "3V3"}, "dmax": 2},     # no such part
        {"type": "near", "part": "R1", "target": {"ref": "U2", "pin": "EN"}, "dmax": 2},       # not connected
        {"type": "near", "part": "C3", "target": {"ref": "U1", "pin": "VIN"}, "dmax": 500},    # absurd distance
        {"type": "edge", "part": "R1", "side": "left"},                                         # not a connector
        {"type": "diff_pair", "nets": ["USB_DP", "USB_DM"]},                                   # wrong net name
        {"type": "teleport", "part": "U1"},                                                    # unknown type
        {"type": "near", "part": "R9", "target": {"ref": "Q1"}, "dmax": 4},                    # valid
    ]
    f = P.merge_llm_rules(sp, proposed, cd)
    codes = sorted(x.code for x in f)
    assert codes == sorted(["PIN_UNKNOWN", "DECAP_TWO_PINS", "REF_UNKNOWN", "NOT_CONNECTED", "DMAX_RANGE",
                            "EDGE_NOT_CONNECTOR", "NET_UNKNOWN", "RULE_TYPE"])
    assert all(x.severity == "warning" for x in f)            # untrusted source: dropped, not fatal
    assert len(sp["rules"]) == n0 + 1 and sp["rules"][-1]["part"] == "R9"


def test_broken_block_rule_is_an_error_and_uncovered_decap_is_reported():
    cd = _cd()
    sp = P.build_spec(cd)
    r = next(r for r in sp["rules"] if r.get("part") == "C9")
    r["target"] = {"ref": "U4", "pin": "1"}                    # real pin (TXD) of the wrong IC, not on +3V3
    f = P.validate(sp, cd)
    assert any(x.code == "NOT_CONNECTED" and x.severity == "error" for x in f)
    assert any(x.code == "DECAP_UNCOVERED" and "C9" in x.message for x in f)


def test_dump_is_plain_json(tmp_path):
    cd = _cd()
    sp = P.build_spec(cd, (50, 35))
    P.merge_llm_rules(sp, [{"type": "teleport"}], cd)
    data = json.loads(P.dump(sp, tmp_path / "s.json").read_text())
    assert data["version"] == 1 and data["board"]["w"] == 50
    assert not any(k.startswith("_") for r in data["rules"] for k in r)


def test_intent_rules_roles_and_fixes():
    cd = _cd()
    sp = P.build_spec(cd, (50, 35))
    n0 = len(sp["rules"])
    proposed = [
        {"type": "apart", "parts": ["buck.U", "uart.U"], "dmin": 8},                     # roles → U1, U3
        {"type": "region", "parts": ["led.D", "led.R"], "frac": [0.5, 0.5, 1, 1]},
        {"type": "relative", "part": "can.R_TERM", "target": {"ref": "can.U"}, "dx": 0, "dy": 4},
        {"type": "edge", "part": "usb.J", "side": "left", "rot": 90},                    # AI may not set angles
        {"type": "fixed", "part": "SW1", "x": 3, "y": 3},                                # nor positions
        {"type": "near", "part": "mcu.C_HF", "target": {"ref": "mcu.U", "pin": "3V"}, "dmax": 2},
        {"type": "near", "part": "C9", "target": {"ref": "U22"}, "dmax": 2},
        {"type": "region", "parts": ["mcu.U"], "frac": [0, 0, 0.2, 0.2], "hard": True},  # module cannot fit
        {"type": "apart", "parts": ["mcu.C_HF", "mcu.U"], "dmin": 30},                   # contradicts block near
    ]
    f = {x.code: x for x in P.merge_llm_rules(sp, proposed, cd)}
    assert set(f) >= {"LLM_COORDS", "PIN_UNKNOWN", "REF_UNKNOWN", "REGION_TOO_SMALL", "CONFLICT"}
    assert "3V3" in f["PIN_UNKNOWN"].fix and "U2" in f["REF_UNKNOWN"].fix
    kept = sp["rules"][n0:]
    assert [r["type"] for r in kept] == ["apart", "region", "relative"]
    assert kept[0]["parts"] == ["U1", "U3"] and kept[2]["target"]["ref"] == "U4"


def test_board_feasibility():
    cd = _cd()
    tight = P.build_spec(cd, (40, 30))
    assert any(x.code == "BOARD_AREA" and x.severity == "error" for x in P.validate(tight, cd))
    sp = P.build_spec(cd, (50, 35))
    f = P.merge_llm_rules(sp, [{"type": "edge", "part": "J1", "side": "left"},
                               {"type": "edge", "part": "U2", "side": "left"}], cd)
    full = [x for x in f if x.code == "EDGE_FULL"]
    assert full and full[0].severity == "warning" and "another edge" in full[0].fix   # llm rule dropped


def test_thermal_expands_to_apart():
    from pathlib import Path
    from hardforge.circuit.compiler import Design, compile_design
    cd = compile_design(Design.load(Path("examples/thermostat/design/thermostat.design.yaml")))
    sp = P.build_spec(cd)
    heat = {r["part"] for r in sp["rules"] if r["type"] == "heat"}
    th = next(r for r in sp["rules"] if r["type"] == "thermal")
    aparts = [r for r in sp["rules"] if r["type"] == "apart" and r["parts"][0] == th["part"]]
    assert heat >= {"U1", "K1"} and {r["parts"][1] for r in aparts} == heat - {th["part"]}
    assert all(r["dmin"] == 10.0 for r in aparts)
    assert not [f for f in P.validate(sp, cd) if f.severity == "error"]
    # an llm thermal rule: expanded and validated like a block rule
    f = P.merge_llm_rules(sp, [{"type": "thermal", "part": "temp.U", "dmin": 6}], cd)
    assert not [x for x in f if x.rule.startswith("llm")]
    assert sum(1 for r in sp["rules"] if r.get("id", "").startswith("llm1.")) == len(heat)


def test_crystal_block_near_its_mcu_pin():
    import yaml
    from pathlib import Path
    from hardforge.circuit.compiler import Design, compile_design
    d = yaml.safe_load(Path("examples/thermostat/design/thermostat.design.yaml").read_text())
    d["blocks"]["xtal"] = {"block": "crystal_hse", "ports": {"GND": "GND"}}
    d["connections"].update({"HSE_IN": ["mcu.PD0", "xtal.XIN"], "HSE_OUT": ["mcu.PD1", "xtal.XOUT"]})
    cd = compile_design(Design(**d))
    assert cd.ok, [i.message for i in cd.issues if i.severity == "error"]
    sp = P.build_spec(cd)
    y = next(r for r, p in cd.parts.items() if p.instance == "xtal" and p.key == "Y")
    u = next(r for r, p in cd.parts.items() if p.instance == "mcu" and p.key == "U")
    near = next(r for r in sp["rules"] if r["type"] == "near" and r["part"] == y)
    assert near["target"] == {"ref": u, "pin": "5"} and near["dmax"] == 4   # PD0-OSC_IN
    assert any(r["type"] == "apart" and r["parts"][0] == y for r in sp["rules"])   # away from heat sources
    assert not [f for f in P.validate(sp, cd) if f.severity == "error"]


def test_height_zone_keeps_tall_and_unknown_parts_out():
    from pathlib import Path
    from hardforge.circuit.compiler import Design, compile_design
    from hardforge.place.height import height, tall_parts
    cd = compile_design(Design.load(Path("examples/bm1_esp32s3_can/design/bm1.design.yaml")))
    tall, unknown = tall_parts(cd, 2.0)
    esp = next(r for r, p in cd.parts.items() if p.part.startswith("ESP32"))
    assert esp in tall and esp not in unknown                         # 3.1 mm from the library
    assert not any(r.startswith(("R", "C")) for r in tall)            # chip passives are low
    assert all(r.startswith(("J", "SW", "K")) for r in unknown)       # connectors, switches: no data
    assert height(NS_PART, "Package_TO_SOT_SMD:SOT-23") == 1.45
    sp = P.build_spec(cd, (50, 35))
    f = P.merge_llm_rules(sp, [{"type": "height", "frac": [0, 0.5, 1, 1], "max_mm": 2}], cd)
    r = next(x for x in sp["rules"] if x.get("id") == "llm1")
    assert set(r["parts"]) == set(tall) and any(x.code == "HEIGHT_UNKNOWN" for x in f)
    f = P.merge_llm_rules(sp, [{"type": "height", "frac": [0, 0.5, 1, 1], "max_mm": 0}], cd)
    assert any(x.code == "HEIGHT_RANGE" for x in f)


class _NoHeight:
    height_mm = None


NS_PART = _NoHeight()
