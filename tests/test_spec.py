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
