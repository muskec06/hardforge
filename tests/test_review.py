from pathlib import Path
from collections import Counter

import pytest

from hardforge.circuit.compiler import Compiler, Design
from hardforge.eda import kicad_cli
from hardforge.eda.kicad_lib import footprint_dir
from hardforge.eda.kicad_pcb import load_fab, write_pcb
from hardforge.eda.kicad_sch import write_schematic
from hardforge.place.review import review

needs_lib = pytest.mark.skipif(footprint_dir() is None, reason="KiCad footprint library not installed")
needs_cli = pytest.mark.skipif(not kicad_cli.available(), reason="kicad-cli not installed")
BM1 = "examples/bm1_esp32s3_can/design/bm1.design.yaml"


@needs_lib
def test_reviewer_flags_naive_packing(tmp_path):
    cd = Compiler().compile(Design.load(BM1))
    r = write_pcb(cd, tmp_path / "p.kicad_pcb", size=(70, 41), placer="pack")
    rv = review(r.path, cd, load_fab())
    codes = Counter(c["code"] for c in rv["checks"] if not c["ok"])
    assert codes["EDGE_CONNECTOR"] == 2 and codes["DECAP_PROXIMITY"] >= 2
    assert rv["summary"]["LAYER_BUDGET"]["ok"] == 1 and rv["summary"]["SINGLE_SIDE"]["ok"] == 1


@pytest.mark.slow
@needs_cli
@needs_lib
def test_engine_board_passes_review_and_drc(tmp_path):
    cd = Compiler().compile(Design.load(BM1))
    sch = tmp_path / "bm1.kicad_sch"
    write_schematic(cd, sch)
    r = write_pcb(cd, tmp_path / "bm1.kicad_pcb", size=(50, 35), pin_nets=kicad_cli.pin_nets(sch),
                  placer="engine", seeds=tuple(range(1, 9)), iters=120000)
    assert r.fits
    rv = review(r.path, cd, load_fab())
    assert rv["passed"] >= rv["total"] - 1, [c for c in rv["checks"] if not c["ok"]]
    for code in ("LAYER_BUDGET", "SINGLE_SIDE", "EDGE_CONNECTOR", "ANTENNA_KEEPOUT", "UI_ACCESS"):
        assert rv["summary"][code]["ok"] == rv["summary"][code]["total"], code
    d = kicad_cli.pcb_drc(r.path)
    assert d["schematic_parity"] == []
    from hardforge.route.grid import antenna_keepouts, check
    res = check(r.path, load_fab(), antenna_keepouts(r.path, cd))
    assert res.ok, (res.failed, res.overflow_cells)
    kinds = Counter(v["type"] for v in d["violations"])
    # only expected leftovers: edge parts' own silk past the edge, adapted ESP32 footprint
    assert set(kinds) <= {"silk_edge_clearance", "lib_footprint_mismatch"}, kinds


@needs_lib
def test_route_check_on_small_board(tmp_path):
    """Grid router finds paths and respects the antenna keep-out on a roomy packing."""
    from hardforge.route.grid import antenna_keepouts, check
    cd = Compiler().compile(Design.load(BM1))
    r = write_pcb(cd, tmp_path / "p.kicad_pcb", size=(70, 41), placer="pack")
    ko = antenna_keepouts(r.path, cd)
    assert ko, "ESP32 antenna wings expected"
    res = check(r.path, load_fab(), ko, max_iter=12)
    assert res.connections > 50 and res.routed >= res.connections - 2
    for net, paths in res.paths.items():
        for path in paths:
            for L, x, y in path:
                assert not any(k[0] <= x <= k[2] and k[1] <= y <= k[3] for k in ko), (net, x, y)


@needs_lib
def test_part_to_edge_dfa(tmp_path):
    """Sierra Circuits DFA 6.5: an SMD part closer than 25 mil to the board edge is flagged."""
    from hardforge.eda.pcb_preview import read_board
    cd = Compiler().compile(Design.load(BM1))
    pcb = tmp_path / "x.kicad_pcb"
    write_pcb(cd, pcb, placer="engine", seeds=(1,), iters=20000)
    fab = load_fab("jlcpcb_2layer")
    chk = [c for c in review(pcb, cd, fab)["checks"] if c["code"] == "PART_TO_EDGE"]
    assert len(chk) == 1 and chk[0]["ok"], chk
    b = read_board(pcb)
    x0 = min(v for e in b["edges"] for v in (e[0], e[2]))
    r = next(f for f in b["footprints"] if f["ref"].startswith("R"))
    text = pcb.read_text()
    i = text.index(f'"Reference" "{r["ref"]}"')
    j = text.rindex("(at ", 0, i)                       # the footprint's own position, just before its fields
    k = text.index(")", j)
    pcb.write_text(text[:j] + f"(at {x0 + 0.5:.3f} {r['y']:.3f}" + text[k:])
    chk = [c for c in review(pcb, cd, fab)["checks"] if c["code"] == "PART_TO_EDGE"][0]
    assert not chk["ok"] and r["ref"] in chk["refs"]


@needs_cli
def test_existing_kicad_schematic_is_reviewed(tmp_path):
    """A KiCad schematic reviewed through kicad-cli's netlist gets the same findings as the design it came from:
    CAN pins with no controller (G031) and a TVS clamping above the motor driver's rating."""
    import json
    from hardforge.agent.mcp_server import handle
    from hardforge.circuit.compiler import compile_design
    from hardforge.core import yamlio
    from hardforge.eda.sch_review import review
    data = Path(__file__).parent / "data"
    for name, code in (("g031_can_bad", "CAN_PIN_NO_CONTROLLER"), ("motor_tvs", "TVS_CLAMP_OVER_RATING")):
        d = yamlio.load(data / f"{name}.design.yaml")
        d["blocks"].pop("tvs", None)                                  # motor: drop the local 24 V TVS
        cd = compile_design(Design(**d))
        write_schematic(cd, tmp_path / name / f"{name}.kicad_sch")
        (tmp_path / name / f"{name}.kicad_pro").write_text("{}")
        r = review(tmp_path / name)                                   # project folder
        assert code in [f["code"] for f in r["findings"]], r["findings"]
        assert r["components"] == len(cd.board.components)
    msg = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
           "params": {"name": "hf_review_schematic", "arguments": {"path": str(tmp_path / "motor_tvs" / "motor_tvs.kicad_sch")}}}
    out = json.loads(handle(msg)["result"]["content"][0]["text"])
    assert out["summary"]["error"] >= 1
