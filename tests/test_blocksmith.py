"""Blocksmith (datasheet → block draft) with a scripted model: lookups, the submit gate, approval."""
import json

from hardforge.agent.blocksmith import Blocksmith, Proposals, search_symbols
from tests.test_architect import NS, Scripted, _call, _resp

BLOCK = open("hardforge/library/blocks/ldo_ap2112k.yaml").read().replace("name: ldo_ap2112k", "name: ldo_xc6206") \
    .replace("{part: AP2112K-3.3}", "{part: XC6206-3.3}").replace("U.VIN, U.EN,", "U.VIN,")
PARTS = """XC6206-3.3:
  symbol: Regulator_Linear:XC6206PxxxMR
  footprint: Package_TO_SOT_SMD:SOT-23-3
  prefix: U
  mpn: XC6206P332MR
  pins: ["1 GND power_in", "2 VO power_out", "3 VI power_in"]
"""


def test_symbol_search_finds_official_parts():
    ids = [h["lib_id"] for h in search_symbols("XC6206")]
    assert "Regulator_Linear:XC6206PxxxMR" in ids


def test_draft_gate_and_approval(tmp_path, monkeypatch):
    good = BLOCK.replace("U.VIN,", "U.VI,").replace("[U.VOUT,", "[U.VO,").replace("to: U.VOUT", "to: U.VO")
    client = Scripted([
        _resp([_call(1, "hf_search_symbols", query="XC6206"), _call(2, "hf_symbol_pins", lib_id="Regulator_Linear:XC6206PxxxMR")]),
        _resp([_call(3, "hf_submit_block", block_yaml=BLOCK, parts_yaml=PARTS, notes="ilk deneme")]),   # wrong pin names
        _resp([_call(4, "hf_submit_block", block_yaml=good, parts_yaml=PARTS, notes="datasheet s.5")]),
        _resp([NS(type="text", text="XC6206 bloğu hazır")], stop="end_turn"),
    ])
    props = Proposals(tmp_path)
    res = Blocksmith(props, client=client).run("XC6206 3.3 V LDO bloğu", datasheet_text="XC6206 ... CIN 1uF COUT 1uF")
    assert res.status == "ok" and res.checks == 2
    refused = json.loads(client.requests[2]["messages"][-1]["content"][0]["content"])
    assert refused["submitted"] is False and "VIN" in json.dumps(refused)
    pins = json.loads(client.requests[1]["messages"][-1]["content"][1]["content"])
    assert "2 VO power_out" in pins["pins"]
    lst = props.list()
    assert [p["name"] for p in lst] == ["ldo_xc6206"] and lst[0]["status"] == "pending" and lst[0]["ok"]
    # approval lands in the approved library dir, which the library loads via HF_LIBRARY_DIRS
    meta = props.decide("ldo_xc6206", True, reviewer="test")
    assert meta["status"] == "approved"
    monkeypatch.setenv("HF_LIBRARY_DIRS", str(tmp_path / "library_approved"))
    from hardforge.circuit.library import default_library
    default_library.cache_clear()
    try:
        lib = default_library()
        assert "ldo_xc6206" in lib.blocks and "XC6206-3.3" in lib.parts and "ldo_ap2112k" in lib.blocks
    finally:
        monkeypatch.delenv("HF_LIBRARY_DIRS")
        default_library.cache_clear()
