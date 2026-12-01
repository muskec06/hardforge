import glob
from collections import Counter

import pytest

from hardforge.circuit.compiler import Compiler, Design
from hardforge.eda import kicad_cli
from hardforge.eda.kicad_lib import footprint_dir, load_footprint
from hardforge.eda.kicad_pcb import PcbWriter, rect_cover, skyline, write_pcb
from hardforge.eda.kicad_sch import write_schematic
from hardforge.eda.pcb_preview import preview_svg, read_board

needs_lib = pytest.mark.skipif(footprint_dir() is None, reason="KiCad footprint library not installed")
needs_cli = pytest.mark.skipif(not kicad_cli.available(), reason="kicad-cli not installed")
BM1 = "examples/bm1_esp32s3_can/design/bm1.design.yaml"


def test_skyline_never_overlaps():
    boxes = [(i, 1 + (i * 7) % 5, 1 + (i * 3) % 4) for i in range(30)]
    pos = skyline(boxes, 0, 0, 20, gap=0.25)
    rects = [(pos[k][0], pos[k][1], pos[k][0] + w, pos[k][1] + h) for k, w, h in boxes]
    for i, a in enumerate(rects):
        assert a[2] <= 20 + 1e-6
        for b in rects[i + 1:]:
            assert a[2] + 0.25 <= b[0] + 1e-6 or b[2] + 0.25 <= a[0] + 1e-6 or \
                   a[3] + 0.25 <= b[1] + 1e-6 or b[3] + 0.25 <= a[1] + 1e-6


@needs_lib
def test_rect_cover_esp32_envelope():
    fp = load_footprint("RF_Module:ESP32-S3-WROOM-1")
    rects = rect_cover(fp.courtyard_segments)
    area = sum((r[2] - r[0]) * (r[3] - r[1]) for r in rects)
    # T shape: antenna keep-out 48 × 21 + module 19.5 × 20.2
    assert len(rects) == 2 and area == pytest.approx(48 * 21 + 19.5 * 20.2, rel=1e-6)


@needs_lib
def test_bm1_placement_is_legal_and_deterministic(tmp_path):
    cd = Compiler().compile(Design.load(BM1))
    a = write_pcb(cd, tmp_path / "a" / "x.kicad_pcb")
    write_pcb(cd, tmp_path / "b" / "x.kicad_pcb")
    assert a.footprints == len(cd.parts) and a.fits
    assert (tmp_path / "a" / "x.kicad_pcb").read_text() == (tmp_path / "b" / "x.kicad_pcb").read_text()
    assert any("thermal via" in x for x in a.adaptations)          # ESP32 0.2 mm vias -> 0.3 mm
    dru = (tmp_path / "a" / "x.kicad_dru").read_text()            # own pads at the fab minimum
    assert "A.Parent == B.Parent" in dru and "(min 0.15mm)" in dru
    w = PcbWriter(cd)
    w.place()
    u2 = w.placed[next(r for r, p in cd.parts.items() if p.part.startswith("ESP32"))]
    body = load_footprint(u2.lib_id).body
    assert u2.y + body[1] == pytest.approx(0)                       # antenna end on the top edge


@needs_cli
@needs_lib
def test_bm1_board_matches_schematic(tmp_path):
    cd = Compiler().compile(Design.load(BM1))
    sch = tmp_path / "bm1.kicad_sch"
    write_schematic(cd, sch)
    r = write_pcb(cd, tmp_path / "bm1.kicad_pcb", pin_nets=kicad_cli.pin_nets(sch))
    d = kicad_cli.pcb_drc(r.path)
    assert d["schematic_parity"] == []
    kinds = Counter(v["type"] for v in d["violations"])
    for bad in ("courtyards_overlap", "clearance", "shorting_items", "copper_edge_clearance",
                "drill_out_of_range", "solder_mask_bridge"):
        assert kinds[bad] == 0, (bad, kinds)
    svg = kicad_cli.export_pcb_svg(r.path, tmp_path / "bm1.svg")
    assert svg.exists() and "viewBox" in svg.read_text()[:2000]


@needs_lib
def test_preview_reads_kicad_demo(tmp_path):
    demo = glob.glob("/usr/share/kicad/demos/stickhub/*.kicad_pcb")
    if not demo:
        pytest.skip("KiCad demos not installed")
    b = read_board(demo[0])
    assert len(b["footprints"]) > 50 and b["edges"]
    out = preview_svg(demo[0], tmp_path / "s.svg")
    assert "ratsnest" in out.read_text()


@needs_lib
@pytest.mark.parametrize("fab", ["jlcpcb_2layer", "jlcpcb_4layer", "sierra_2layer", "sierra_4layer"])
def test_dfm_silk_to_pad_and_mask_web(tmp_path, fab):
    """Sierra Circuits-style DFM guards: a silkscreen-to-pad DRC rule and a minimum solder mask web."""
    cd = Compiler().compile(Design.load(BM1))
    r = write_pcb(cd, tmp_path / "x.kicad_pcb", fab=fab)
    dru = r.path.with_suffix(".kicad_dru").read_text()
    assert '(rule "hf_silk_to_pad"' in dru and "silk_clearance (min 0.15mm)" in dru and "severity" not in dru
    assert "(solder_mask_min_width 0.1" in r.path.read_text()
