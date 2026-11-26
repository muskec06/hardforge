"""Mounting holes: a library block pins an NPTH hole to a board corner; the engine never moves it."""
import pytest
import yaml

from hardforge.circuit.compiler import Design, compile_design
from hardforge.eda.kicad_lib import footprint_dir
from hardforge.place import spec as pspec

BM1 = "examples/bm1_esp32s3_can/design/bm1.design.yaml"


def _design(tmp_path, corners):
    d = yaml.safe_load(open(BM1))
    for c in corners:
        d["blocks"]["mh_" + c] = {"block": "mounting_hole_m3", "params": {"corner": c, "inset": 4}}
    p = tmp_path / "mh.design.yaml"
    p.write_text(yaml.safe_dump(d, allow_unicode=True, sort_keys=False))
    return p


def test_fixed_rule_from_block_is_trusted(tmp_path):
    cd = compile_design(Design.load(_design(tmp_path, ["bl"])))
    sp = pspec.build_spec(cd, (60, 42))
    fx = [r for r in sp["rules"] if r["type"] == "fixed"]
    assert fx == [{**fx[0], "corner": "bl", "inset": 4.0}] and fx[0]["source"].startswith("block:")
    assert not [f for f in pspec.validate(sp, cd) if f.code == "LLM_COORDS"]
    # the same rule from an LLM is refused: positions come from the user or a mechanical drawing
    bad = pspec.merge_llm_rules(sp, [{"type": "fixed", "part": fx[0]["part"], "corner": "tl", "inset": 4}], cd)
    assert any(f.code == "LLM_COORDS" for f in bad)


@pytest.mark.skipif(not footprint_dir(), reason="KiCad footprints not installed")
def test_holes_stay_in_their_corners(tmp_path):
    from hardforge.eda.kicad_pcb import board_positions
    from hardforge.place import flow
    rep = flow.run(_design(tmp_path, ["tl", "bl", "br"]), out_dir=tmp_path / "out", size=(60, 42),
                   seeds=2, iters=40000, verify=False, route_check=False)
    assert rep["fits"], rep.get("suggestions")
    pos = board_positions(tmp_path / "out" / "bm1_esp32s3_can.kicad_pcb")
    holes = sorted(v[:2] for k, v in pos.items() if k.startswith("H"))
    assert holes == [(4.0, 4.0), (4.0, 38.0), (56.0, 38.0)]
