"""Open connections after routing: listed for the user and drawn on the routed SVG; the finish step's grid."""
from hardforge.place import flow

DRC = {"unconnected_items": [{"items": [
    {"description": "Pad 9 [/RS485_DIR] of U2 on F.Cu", "pos": {"x": 149.3, "y": 119.0875}, "uuid": "a"},
    {"description": "Track [/RS485_DIR] on F.Cu, length 1.27 mm", "pos": {"x": 157.465, "y": 118.675}, "uuid": "b"}]}],
    "violations": []}


def test_open_list_names_the_net_and_both_ends():
    o = flow._open_list(DRC)
    assert o == [{"net": "RS485_DIR", "ends": [
        {"item": "Pad 9 [/RS485_DIR] of U2 on F.Cu", "x": 149.3, "y": 119.09},
        {"item": "Track [/RS485_DIR] on F.Cu, length 1.27 mm", "x": 157.47, "y": 118.67}]}]


def test_mark_open_draws_on_the_svg(tmp_path):
    svg = tmp_path / "b.svg"
    svg.write_text('<svg viewBox="97 97 83 51"><g/></svg>')
    flow.mark_open(svg, flow._open_list(DRC))
    t = svg.read_text()
    assert t.endswith("</svg>") and 'id="hf-open"' in t and t.count("<circle") == 2 and "RS485_DIR" in t


def test_finish_without_kicad_only_lists(monkeypatch, tmp_path):
    from hardforge.route import freeroute
    monkeypatch.setattr(freeroute, "_drc", lambda p: DRC)
    pcb = tmp_path / "x.routed.kicad_pcb"
    pcb.write_text("")
    rt = flow._finish_open({"pcb": str(pcb), "unconnected": 1, "errors": 2}, {}, "GND")   # copper errors: no finish
    assert "finish" not in rt and rt["open_connections"][0]["net"] == "RS485_DIR"


def test_finish_packages_are_installed_and_a_missing_one_is_loud(monkeypatch, tmp_path):
    """The step runs in a subprocess whose errors read as "no path": without numpy it closed nothing, silently."""
    import sys

    import pytest

    import numpy  # noqa: F401  (declared in pyproject.toml: the Docker image has only what is declared)
    import PIL.ImageDraw  # noqa: F401
    from hardforge.route import finish
    monkeypatch.setitem(sys.modules, "numpy", None)
    with pytest.raises(ImportError):
        finish.finish(tmp_path / "a.kicad_pcb", tmp_path / "b.kicad_pcb")


def test_a_new_track_goes_around_the_switch_node(tmp_path):
    """A closed connection may not cut the ground under a switch node when there is a way around it."""
    import pytest
    pcbnew = pytest.importorskip("pcbnew")
    from hardforge.route import finish
    mm = pcbnew.FromMM
    b = pcbnew.BOARD()
    nets = {n: pcbnew.NETINFO_ITEM(b, n) for n in ("/A", "/buck_SW")}
    for n in nets.values():
        b.Add(n)
    for p, q in (((0, 0), (20, 0)), ((20, 0), (20, 20)), ((20, 20), (0, 20)), ((0, 20), (0, 0))):
        e = pcbnew.PCB_SHAPE(b, pcbnew.SHAPE_T_SEGMENT)
        e.SetStart(pcbnew.VECTOR2I(mm(p[0]), mm(p[1])))
        e.SetEnd(pcbnew.VECTOR2I(mm(q[0]), mm(q[1])))
        e.SetLayer(pcbnew.Edge_Cuts)
        b.Add(e)

    def track(layer, net, x0, y0, x1, y1):
        t = pcbnew.PCB_TRACK(b)
        t.SetStart(pcbnew.VECTOR2I(mm(x0), mm(y0)))
        t.SetEnd(pcbnew.VECTOR2I(mm(x1), mm(y1)))
        t.SetWidth(mm(0.2))
        t.SetLayer(layer)
        b.Add(t)
        t.SetNet(nets[net])
        return str(t.m_Uuid.AsString())
    ends = [track(pcbnew.B_Cu, "/A", x, 10, x + 0.5, 10) for x in (6, 13.5)]
    track(pcbnew.F_Cu, "/buck_SW", 10, 8, 10, 12)
    src = tmp_path / "a.kicad_pcb"
    b.Save(str(src))

    def crosses(avoid):
        out = tmp_path / "b.kicad_pcb"
        r = finish._route_one({"in": str(src), "out": str(out), "a": ends[0], "b": ends[1], "avoid": avoid})
        assert r["ok"], r
        sw = pcbnew.SEG(pcbnew.VECTOR2I(mm(10), mm(8)), pcbnew.VECTOR2I(mm(10), mm(12)))
        return any(t.GetNetname() == "/A" and t.GetEffectiveShape(t.GetLayer()).Collide(sw, mm(0.3))
                   for t in pcbnew.LoadBoard(str(out)).GetTracks() if t.Type() == pcbnew.PCB_TRACE_T)
    assert crosses([]) and not crosses(["buck/SW"])


def test_the_flow_hands_over_board_net_names(monkeypatch, tmp_path):
    """The block rule says "SW", the board "buck_SW": the finish step must get the name it can find."""
    from pathlib import Path

    from hardforge.circuit.compiler import Design, compile_design
    from hardforge.place import spec
    from hardforge.route import emc, finish, freeroute
    cd = compile_design(Design.load(Path("hardforge/library/examples/motor_driver.design.yaml")))
    nets = emc.critical_nets(spec.build_spec(cd, None), cd)
    assert "buck/SW" in nets
    monkeypatch.setattr(freeroute, "_drc", lambda p: DRC)
    seen = {}
    monkeypatch.setattr(finish, "finish", lambda *a, **k: seen.update(k) or
                        {"open_before": 1, "open_after": 1, "kept": 0})
    flow._finish_open({"pcb": str(tmp_path / "x.routed.kicad_pcb"), "unconnected": 1, "errors": 0}, {}, "GND",
                      avoid=nets)
    assert "buck/SW" in seen["avoid"]
