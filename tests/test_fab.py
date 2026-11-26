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
