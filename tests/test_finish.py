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
