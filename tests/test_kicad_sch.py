from pathlib import Path

import pytest

from hardforge.circuit.compiler import compile_design
from hardforge.eda import kicad_cli
from hardforge.eda import sexpr as S
from hardforge.eda.kicad_lib import symbol_dir
from hardforge.eda.kicad_sch import _flatten, write_schematic

ROOT = Path(__file__).resolve().parents[1]
DESIGN = ROOT / "examples/thermostat/design/thermostat.design.yaml"
needs_lib = pytest.mark.skipif(symbol_dir() is None, reason="KiCad kütüphaneleri yok")
needs_cli = pytest.mark.skipif(not kicad_cli.available(), reason="kicad-cli yok")


@needs_lib
def test_flatten_extends_keeps_parent_graphics_and_child_props():
    flat = _flatten("Power_Protection", "USBLC6-2SC6")
    assert flat[1] == "Power_Protection:USBLC6-2SC6"
    assert S.value(flat, "extends") == ""
    subs = [str(c[1]) for c in S.children(flat, "symbol")]
    assert subs and all(n.startswith("USBLC6-2SC6_") for n in subs)
    props = {str(p[1]): str(p[2]) for p in S.children(flat, "property")}
    assert props["Value"] == "USBLC6-2SC6"


@needs_lib
def test_schematic_is_deterministic(tmp_path):
    cd = compile_design(DESIGN)
    a, b = tmp_path / "a.kicad_sch", tmp_path / "b.kicad_sch"
    write_schematic(cd, a)
    write_schematic(cd, b)
    assert a.read_text() == b.read_text()
    tree = S.parse(a.read_text())
    assert S.value(tree, "version") == "20250114"
    refs = {S.value(i, "reference") for s in S.children(tree, "symbol")
            for i in [S.child(S.child(S.child(s, "instances"), "project"), "path")]}
    assert set(cd.board.components) <= refs


@needs_lib
@needs_cli
def test_schematic_erc_clean_and_roundtrip(tmp_path):
    cd = compile_design(DESIGN)
    sch = tmp_path / "thermostat.kicad_sch"
    write_schematic(cd, sch)
    errs = [v for v in kicad_cli.erc(sch) if v["type"] != "lib_symbol_issues"]
    assert errs == []
    assert kicad_cli.roundtrip(cd.board, sch) == []
