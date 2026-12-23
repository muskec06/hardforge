"""4-layer boards: JLCPCB 4-layer profile, In1.Cu GND plane (power layer), In2.Cu signal + pour."""
from pathlib import Path

import pytest

from hardforge.circuit.compiler import BoardIntent, Compiler, Design
from hardforge.core import yamlio
from hardforge.eda import kicad_cli
from hardforge.eda.kicad_pcb import copper_layers, load_fab, write_pcb

RP = "hardforge/library/examples/rp2040_logger.design.yaml"


def _board(tmp_path) -> Path:
    d = yamlio.loads(Path(RP).read_text())
    d["board"]["layers"] = 4
    cd = Compiler().compile(Design(**d))
    pcb = tmp_path / "rp4.kicad_pcb"
    write_pcb(cd, pcb, fab=cd.design.board.fab)
    return pcb


def test_profile_and_layer_table():
    assert BoardIntent(layers=4).fab == "jlcpcb_4layer" and BoardIntent().fab == "jlcpcb_2layer"
    f4 = load_fab("jlcpcb_4layer")
    assert f4["layers"] == 4 and f4["planes"] == {"In1.Cu": "GND"}
    assert copper_layers(f4) == [(0, "F.Cu", "signal"), (4, "In1.Cu", "power"), (6, "In2.Cu", "signal"),
                                 (2, "B.Cu", "signal")]
    assert [n for _, n, _ in copper_layers(load_fab())] == ["F.Cu", "B.Cu"]


def test_board_header_has_four_copper_layers(tmp_path):
    from hardforge.eda.pcb_preview import read_board
    assert read_board(_board(tmp_path))["copper_layers"] == 4


@pytest.mark.skipif(not kicad_cli.available(), reason="kicad-cli")
def test_gerbers_include_inner_layers(tmp_path):
    from hardforge.fab.export import board_layers, gerbers
    pcb = _board(tmp_path)
    assert board_layers(pcb)["In1.Cu"] == "g1" and board_layers(pcb)["In2.Cu"] == "g2"
    exts = {p.suffix for p in gerbers(pcb, tmp_path / "g")}
    assert {".g1", ".g2", ".gtl", ".gbl"} <= exts


def test_plane_layer_and_pour_zones(tmp_path):
    pcbnew = pytest.importorskip("pcbnew")
    from hardforge.route import freeroute, pcbops
    pcb = _board(tmp_path)
    b = pcbnew.LoadBoard(str(pcb))
    assert b.GetLayerType(pcbnew.In1_Cu) == pcbnew.LT_POWER
    # the crystal sits on F.Cu over the In1 plane: only the pad-gap strips on F.Cu, no far-layer area
    rects = pcbops.crystal_rects(b)
    assert rects and all(r[0] == pcbnew.F_Cu for r in rects)
    dsn = tmp_path / "rp4.dsn"
    freeroute._ops("prepare", **{"in": str(pcb), "out": str(tmp_path / "p.kicad_pcb"), "dsn": str(dsn), "keepouts": []})
    assert "(type power)" in dsn.read_text()
    out = tmp_path / "poured.kicad_pcb"
    r = freeroute._ops("pour", **{"in": str(pcb), "out": str(out), "net": "GND", "keepouts": [],
                                  "fab": load_fab("jlcpcb_4layer"), "targets": [], "stitch": 5})
    assert r["ok"]
    zl = {pcbnew.LoadBoard(str(out)).GetLayerName(z.GetFirstLayer()) for z in pcbnew.LoadBoard(str(out)).Zones()
          if z.GetZoneName() == "pour_GND"}
    assert zl == {"F.Cu", "In1.Cu", "In2.Cu", "B.Cu"}


@pytest.mark.slow
def test_gateway_routes_on_four_layers(tmp_path):
    """Regression guard for the routing chain on the densest example (86 parts, 4 layers): no copper errors (straps,
    keep-outs, pours), the EMC checks hold, at most a couple of open connections (Freerouting varies run to run)."""
    from hardforge.place import flow
    from hardforge.route import freeroute
    if not (freeroute.available() and kicad_cli.available()):
        pytest.skip("Freerouting / KiCad")
    # Runs end at 2–4 open (bench mean 2.5; 23 Dec CI: one 4). Like BM1 (test_route.py), a run over the limit gets
    # one more try and two in a row are a regression. Copper errors never pass.
    for attempt in range(2):
        rep = flow.run("hardforge/library/examples/gateway.design.yaml", out_dir=tmp_path / f"try{attempt}", route=True,
                       cad=False)
        rt = rep["routing"]
        assert rt["errors"] == 0, rt.get("violations")
        if rt["unconnected"] <= 3:
            break
    assert rt["unconnected"] <= 3, rt.get("unconnected_nets")
    assert rep["emc"]["passed"] >= rep["emc"]["total"] - 1, [c for c in rep["emc"]["checks"] if not c["ok"]]
    assert rep["review"]["passed"] >= rep["review"]["total"] - 1
