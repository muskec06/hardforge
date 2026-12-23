"""M3.2 manufacturing outputs: BOM grouping, Excellon parsing (no KiCad needed)."""
import csv

from hardforge.fab import export as fx


def _fp(ref, value, fp="R_0402_1005Metric", mpn="", lcsc="", **kw):
    return {"ref": ref, "value": value, "footprint": fp, "mpn": mpn, "lcsc": lcsc, "side": "Top",
            "skip_pos": False, "skip_bom": False, "holes": 0, **kw}


def test_bom_groups_by_value_footprint_and_part(tmp_path):
    fps = [_fp("R10", "10k"), _fp("R2", "10k"), _fp("R1", "1k"), _fp("C1", "100n", "C_0402_1005Metric"),
           _fp("U1", "ESP32-S3-WROOM-1", "ESP32-S3-WROOM-1", mpn="ESP32-S3-WROOM-1-N8", lcsc="C2913202"),
           _fp("H1", "MountingHole", "MountingHole_3.2mm", skip_bom=True)]
    rows = fx.bom(fps, tmp_path / "b.csv")
    by = {r["Designator"]: r for r in rows}
    assert set(by) == {"C1", "R1", "R2,R10", "U1"}             # natural ref order inside a line
    assert by["U1"]["Comment"] == "ESP32-S3-WROOM-1-N8" and by["U1"]["LCSC Part #"] == "C2913202"
    assert by["R2,R10"]["Quantity"] == 2
    head = next(csv.reader((tmp_path / "b.csv").open()))
    assert head == ["Comment", "Designator", "Footprint", "LCSC Part #", "Quantity"]


def test_drill_hits_and_tools(tmp_path):
    f = tmp_path / "x-PTH.drl"
    f.write_text("M48\nMETRIC\nT1C0.300\nT2C1.000\n%\nG90\nG05\nT1\nX10.0Y-5.0\nX11.5Y-5.0\n"
                 "T2\nX20.0Y-6.0G85X21.0Y-6.0\nM30\n")
    hits, tools = fx._drill_hits([f])
    assert hits == 3 and tools == [0.3, 1.0]                  # the slot (X..G85X..) counts once


def test_silk_segment_clipped_at_board_edge():
    import pytest
    from hardforge.eda.kicad_pcb import _clip_segment
    box = (0.1, 0.1, 49.9, 34.9)
    a, b = _clip_segment((-3.0, 10.0), (5.0, 10.0), box)          # crosses the left edge
    assert a == pytest.approx((0.1, 10.0)) and b == pytest.approx((5.0, 10.0))
    assert _clip_segment((-3.0, 10.0), (-1.0, 12.0), box) is None  # fully off the board
    assert _clip_segment((1.0, 1.0), (2.0, 2.0), box) == ((1.0, 1.0), (2.0, 2.0))
    assert _clip_segment((-1.0, 0.0), (0.12, 0.0), box) is None    # misses the box


def test_jlc_rotation_table():
    from hardforge.fab.rotation import correction, jlc_rotation
    assert correction("Package_TO_SOT_SMD:SOT-23") == 180
    assert correction("SOT-23-6") == 180
    assert correction("SOT-223-3_TabPin2") == 180
    assert correction("SOIC-8_3.9x4.9mm_P1.27mm") == 270
    assert correction("R_0603_1608Metric") == 0
    assert correction("ESP32-S3-WROOM-1") is None
    assert jlc_rotation("QFN-24-1EP_4x4mm_P0.5mm", 90, "Top") == (0, True)
    assert jlc_rotation("SOT-23", 90, "Bottom") == (90, False)


def test_lcsc_map_fills_bom(tmp_path):
    # placeholder numbers: only the lookup is tested
    m = tmp_path / "x.lcsc.csv"
    m.write_text("Comment,Footprint,LCSC Part #,Designator\n10k,R_0603_1608Metric,C100001,R1\n"
                 "LMR36510,,C100002,\n100n,C_0402_1005Metric,,C1\n")
    lc = fx.load_lcsc(m)
    assert lc == {("10k", "R_0603_1608Metric"): "C100001", ("LMR36510", ""): "C100002"}
    fps = [_fp("R1", "10k", "R_0603_1608Metric"), _fp("U1", "buck", "SOIC-8", mpn="LMR36510"), _fp("C1", "100n", "C_0402_1005Metric")]
    by = {r["Designator"]: r["LCSC Part #"] for r in fx.bom(fps, tmp_path / "b.csv", lc)}
    assert by == {"R1": "C100001", "U1": "C100002", "C1": ""}
    assert fx.load_lcsc(tmp_path / "none.csv") == {}


def test_tint_glb_gives_bodies_a_material(tmp_path):
    import json
    import struct
    from hardforge.fab.cad import tint_glb
    doc = {"asset": {"version": "2.0"}, "materials": [{"name": "pad"}],
           "meshes": [{"primitives": [{"attributes": {}, "material": 0}, {"attributes": {}}]}]}
    js = json.dumps(doc).encode()
    js += b" " * ((4 - len(js) % 4) % 4)
    binc = b"\0" * 8
    body = struct.pack("<I", len(js)) + b"JSON" + js + struct.pack("<I", len(binc)) + b"BIN\0" + binc
    p = tmp_path / "x.glb"
    p.write_bytes(b"glTF" + struct.pack("<II", 2, 12 + len(body)) + body)
    assert tint_glb(p) == 1
    data = p.read_bytes()
    jlen = struct.unpack("<I", data[12:16])[0]
    out = json.loads(data[20:20 + jlen])
    assert struct.unpack("<I", data[8:12])[0] == len(data) and jlen % 4 == 0
    assert [pr.get("material") for pr in out["meshes"][0]["primitives"]] == [0, 1]
    assert data[20 + jlen + 4:20 + jlen + 8] == b"BIN\0"
    assert tint_glb(p) == 0


def test_substitute_missing_3d_model_with_same_body_sibling(tmp_path, monkeypatch):
    from hardforge.fab.cad import substitute_models
    lib = tmp_path / "3d" / "Package_DFN_QFN.3dshapes"
    lib.mkdir(parents=True)
    (lib / "QFN-48-1EP_7x7mm_P0.5mm_EP5.15x5.15mm.step").write_text("x")
    (lib / "QFN-24-1EP_4x4mm_P0.5mm_EP2.6x2.6mm.step").write_text("x")
    monkeypatch.setenv("KICAD9_3DMODEL_DIR", str(tmp_path / "3d"))
    pcb = tmp_path / "b.kicad_pcb"
    pcb.write_text('(model "${KICAD9_3DMODEL_DIR}/Package_DFN_QFN.3dshapes/QFN-48-1EP_7x7mm_P0.5mm_EP5.6x5.6mm.step"\n'
                   '(model "${KICAD9_3DMODEL_DIR}/Package_DFN_QFN.3dshapes/QFN-24-1EP_4x4mm_P0.5mm_EP2.6x2.6mm.step"\n')
    assert substitute_models(pcb) == [{"from": "QFN-48-1EP_7x7mm_P0.5mm_EP5.6x5.6mm",
                                       "to": "QFN-48-1EP_7x7mm_P0.5mm_EP5.15x5.15mm"}]
    t = pcb.read_text()
    assert "EP5.15x5.15mm.step" in t and "EP5.6x5.6mm" not in t and "QFN-24-1EP_4x4mm_P0.5mm_EP2.6x2.6mm.step" in t


def test_library_lcsc_map_is_well_formed():
    # shared LCSC map (hardforge/library/lcsc.csv): BOM columns, filled numbers in C-format
    import csv
    from hardforge.fab import export
    rows = list(csv.DictReader(export.LIBRARY_LCSC.open(newline="")))
    assert rows and {"Comment", "Footprint", "LCSC Part #"} <= set(rows[0])
    assert all(export.LCSC_RX.match(r["LCSC Part #"].strip()) for r in rows if r["LCSC Part #"].strip())


def test_jlc_place_uses_the_parts_own_drawing():
    from hardforge.fab.rotation import jlc_place
    # 1x06 header: KiCad's anchor is pin 1 with the pins running down, JLCPCB's drawing is centred and horizontal
    hdr = "PinHeader_1x06_P2.54mm_Vertical"
    assert jlc_place(hdr, "C492405", 10, -20, 0, "Top") == (10, -26.35, 270, True)
    x, y, rot, ok = jlc_place(hdr, "C492405", 10, -20, 90, "Top")          # 90° ccw: the pins run to the right
    assert (round(x, 3), round(y, 3), rot, ok) == (16.35, -20, 0, True)
    # the same package, drawn differently from part to part
    assert jlc_place("SOT-23", "C81464", 0, 0, 0, "Top")[2] == 180 and jlc_place("SOT-23", "C14486", 0, 0, 0, "Top")[2] == 270
    assert jlc_place("SOT-23", "", 1, 2, 0, "Top") == (1, 2, 180, True)     # unknown number: the general table
    assert jlc_place(hdr, "C492405", 1, 2, 0, "Bottom") == (1, 2, 0, False)


def test_every_lcsc_number_has_its_placement():
    """A new number in lcsc.csv needs tools/jlc_placement.py run again, or its angle and origin are a guess."""
    from hardforge.fab import rotation
    known = {"C19077549", "C5713330", "C2886894"}            # no drawing, or its pads do not fit: flagged in the CPL
    with fx.LIBRARY_LCSC.open(newline="") as f:
        rows = {(r["LCSC Part #"], r["Footprint"]) for r in csv.DictReader(f) if r["LCSC Part #"]}
    assert {c for c, fp in rows - set(rotation._placement())} <= known
