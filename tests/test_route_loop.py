"""Placement↔route loop: which parts get inflated around routing problems (no KiCad needed)."""
from hardforge.eda import pcb_preview
from hardforge.place import flow


def _pad(num, x, y, w=0.3, h=0.8, net=""):
    return {"num": str(num), "x": x, "y": y, "w": w, "h": h, "net": net}


def test_parts_near_picks_multipin_parts_next_to_problems(monkeypatch):
    board = {"footprints": [
        {"ref": "U3", "x": 11.75, "y": 20, "pads": [_pad(i, 10 + 0.5 * i, 20, net="/TX" if i == 4 else "") for i in range(1, 9)]},
        {"ref": "U5", "pads": [_pad(i, 10 + 0.5 * i, 23) for i in range(1, 9)]},   # close, but not on the net
        {"ref": "U4", "pads": [_pad(i, 40 + i, 40) for i in range(1, 9)]},         # far away
        {"ref": "C5", "pads": [_pad(1, 11, 21), _pad(2, 12, 21)]},                  # passive: never inflated
        {"ref": "J2", "pads": [_pad(i, 10 + i, 22) for i in range(1, 12)]},        # connector: stays on its edge
    ]}
    monkeypatch.setattr(pcb_preview, "read_board", lambda pcb: board)
    assert flow._parts_near("x.kicad_pcb", [("TX", 12.0, 21.5)]) == {"U3": {2}}    # pad 4 is right of centre
    assert set(flow._parts_near("x.kicad_pcb", [("", 12.0, 21.5)])) == {"U3", "U5"}  # copper error: any net
    assert flow._parts_near("x.kicad_pcb", [("TX", 30.0, 30.0)]) == {}


def test_side_follows_footprint_rotation(monkeypatch):
    # a pad 2 mm above the centre of a part rotated by 90° is on the part's own left or right side
    pads = [_pad(i, 10, 10, net="") for i in range(1, 5)] + [_pad(9, 10, 8, net="/X")]
    monkeypatch.setattr(pcb_preview, "read_board",
                        lambda pcb: {"footprints": [{"ref": "U1", "x": 10, "y": 10, "rot": 90, "pads": pads}]})
    assert flow._parts_near("x", [("X", 10, 8)])["U1"] & {0, 2}


def test_route_score_counts_open_and_errors():
    assert flow._route_score({"unconnected": 2, "errors": 1}) == 3
    assert flow._route_score({"unconnected": 0, "errors": 0}) == 0
