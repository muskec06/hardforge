import pytest

from hardforge.circuit.compiler import Compiler, Design
from hardforge.eda.kicad_lib import footprint_dir, load_footprint
from hardforge.place import engine as E

needs_lib = pytest.mark.skipif(footprint_dir() is None, reason="KiCad footprint library not installed")
BM1 = "examples/bm1_esp32s3_can/design/bm1.design.yaml"


def _bm1(**board):
    d = Design.load(BM1)
    for k, v in board.items():
        setattr(d.board, k, v)
    cd = Compiler().compile(d)
    pin_net = {(pr.ref, pr.pin): n for n, net in cd.board.nets.items() for pr in net.nodes}
    return cd, pin_net


def test_rotation_convention():
    # KiCad: positive angle = counter-clockwise on screen (y down): +x goes up
    assert E.rot_pt(1, 0, 90) == (0, -1)
    for d in ("+x", "-x", "+y", "-y"):
        v = {"+x": (1, 0), "-x": (-1, 0), "+y": (0, 1), "-y": (0, -1)}[d]
        for edge, want in (("top", (0, -1)), ("bottom", (0, 1)), ("left", (-1, 0)), ("right", (1, 0))):
            got = E.rot_pt(*v, E._edge_rot(d, edge))
            assert (round(got[0]), round(got[1])) == want


@needs_lib
def test_outward_direction_of_edge_parts():
    usb = load_footprint("Connector_USB:USB_C_Receptacle_HRO_TYPE-C-31-M-12")
    term = load_footprint("TerminalBlock_Phoenix:TerminalBlock_Phoenix_PT-1,5-5-3.5-H_1x05_P3.50mm_Horizontal")
    esp = load_footprint("RF_Module:ESP32-S3-WROOM-1")
    assert E._out_dir(usb)[0] == "+y"        # receptacle mouth
    assert E._out_dir(term)[0] == "+y"       # wire entry
    assert E._out_dir(esp) == ("-y", -12.75)  # antenna end
    cd, pin_net = _bm1()
    u2 = next(g for g in E.build_geometry(cd, pin_net) if g.keepouts)
    assert u2.antenna == [(-9.0, -12.75, 9.0, -6.75)]


@pytest.mark.slow
@needs_lib
def test_bm1_fits_50x35_with_rules():
    cd, pin_net = _bm1()
    geos, r = E.place(cd, pin_net, (50, 35), seeds=tuple(range(1, 9)), iters=120000)
    assert r.legal, r.breakdown
    near = [x for x in r.rule_report if x["rule"] == "near"]
    decaps = [x for x in near if x["label"].startswith(("C9→", "C13→", "C11→", "C14→"))]
    assert all(x["ok"] for x in decaps), decaps
    assert sum(not x["ok"] for x in r.rule_report) <= 1
    # every edge part flush with an edge, facing out
    for g, e in zip(geos, r.edge):
        assert (e is not None) == g.edge


@needs_lib
def test_board_intent_fixes_edges():
    cd, pin_net = _bm1(edges={"usb": "left", "conn": "bottom"})
    geos, r = E.place(cd, pin_net, (60, 40), seeds=(1,), iters=15000)
    edge = {g.instance: e for g, e in zip(geos, r.edge) if g.edge}
    assert edge["usb"] == "left" and edge["conn"] == "bottom"
    with pytest.raises(ValueError):
        E.build_geometry(_bm1(edges={"usb": "north"})[0], pin_net)


@pytest.mark.slow
@needs_lib
def test_intent_rules_are_met_by_the_engine():
    from hardforge.place import spec as P
    cd, pin_net = _bm1()
    sp = P.build_spec(cd, (50, 35))
    f = P.merge_llm_rules(sp, [
        {"type": "apart", "parts": ["buck.U", "uart.U"], "dmin": 8},
        {"type": "region", "parts": ["led.D", "led.R"], "frac": [0.5, 0.5, 1, 1]},
        {"type": "relative", "part": "can.R_TERM", "target": {"ref": "can.U"}, "dx": 0, "dy": 4, "tol": 3},
    ], cd)
    assert not [x for x in f if x.severity == "error"]
    _, res = E.place(cd, pin_net, (50, 35), seeds=tuple(range(1, 9)), iters=120000, spec=sp)
    intent = {x["rule"]: x for x in res.rule_report if x["rule"] in ("apart", "region", "relative")}
    assert res.legal and set(intent) == {"apart", "region", "relative"}
    assert all(x["ok"] for x in intent.values()), intent


def test_pick_prefers_less_congested_within_slack():
    from hardforge.place.engine import Result, pick
    mk = lambda seed, cost, rudy, legal=True: Result([], [], [], [], cost, legal, {"rudy_peak": rudy}, [], seed)
    assert pick([mk(1, 100, 2.0), mk(2, 102, 1.5), mk(3, 110, 1.0)]).seed == 2   # 3 is outside 3 %
    assert pick([mk(1, 100, 2.0), mk(2, 50, 1.0, legal=False)]).seed == 1        # legality first


def test_facing_rule_wants_the_part_outside_the_body_in_line_with_the_pin():
    ic = E.Geo("U", "u", "x", (-3, -3, 3, 3), [], [("6", -2.8, 0.0, 0.4, 0.3, "OSC")])
    xt = E.Geo("Y", "y", "x", (-1, -1, 1, 1), [], [("1", 0.0, 0.0, 0.5, 0.5, "OSC")])
    r = E.Rule("near", [1], (0, "6"), 5.0, extra={"facing": True})
    p = E.Placer([ic, xt], [r], (40, 40))
    pos = lambda x, y: ([20, x], [20, y], [0, 0])
    assert p.facing_err(r, pos(15.5, 20)) == 0.0             # left of the body, in line with pin 6
    assert p.facing_err(r, pos(15.5, 23.0)) == pytest.approx(2.0)   # left, but 2 mm below the pin line
    assert p.facing_err(r, pos(20, 15.5)) > 0.0              # above the body: the wrong side


def test_facing_rule_keeps_other_satellites_out_of_the_strip():
    ic = E.Geo("U", "u", "x", (-3, -3, 3, 3), [], [("6", -2.8, 0.0, 0.4, 0.3, "OSC"), ("7", -2.8, 0.5, 0.4, 0.3, "R")])
    xt = E.Geo("Y", "y", "x", (-1, -1, 1, 1), [], [("1", 0.0, 0.0, 0.5, 0.5, "OSC")])
    cn = E.Geo("C", "c", "x", (-0.5, -0.25, 0.5, 0.25), [], [("1", 0.0, 0.0, 0.3, 0.3, "R")])
    r = E.Rule("near", [1], (0, "6"), 5.0, extra={"facing": True, "guards": [2]})
    p = E.Placer([ic, xt, cn], [r, E.Rule("near", [2], (0, "7"), 4.0)], (40, 40))
    assert 0 in p.part_rules[2]                              # moving the capacitor re-scores the rule
    pos = lambda cx, cy: ([20, 14.0, cx], [20, 20, cy], [0, 0, 0])
    assert p.facing_err(r, pos(16.0, 20.0)) > 0.5            # the capacitor between pin 6 and the crystal
    assert p.facing_err(r, pos(16.0, 24.0)) == 0.0           # beside the strip: fine


def test_satellites_of_the_target_become_guards():
    rs = [E.Rule("near", [1], (0, "6"), 5.0, extra={"facing": True}), E.Rule("near", [2], (0, "7"), 4.0),
          E.Rule("near", [3], (1, "1"), 2.0)]           # 3 sits by the crystal, not by the IC: no guard
    E.set_facing_guards(rs)
    assert rs[0].extra["guards"] == [2] and "guards" not in rs[1].extra


def test_facing_rule_turns_the_long_side_along_the_edge():
    ic = E.Geo("U", "u", "x", (-3, -3, 3, 3), [], [("6", -2.8, 0.0, 0.4, 0.3, "OSC")])
    xt = E.Geo("Y", "y", "x", (-1.6, -1.25, 1.6, 1.25), [], [("1", 0.0, 0.0, 0.5, 0.5, "OSC")])
    r = E.Rule("near", [1], (0, "6"), 5.0, extra={"facing": True})
    p = E.Placer([ic, xt], [r], (40, 40))
    flat, turned = p.facing_err(r, ([20, 15.0], [20, 20], [0, 0])), p.facing_err(r, ([20, 15.0], [20, 20], [0, 90]))
    assert flat == pytest.approx(0.7) and turned == 0.0      # 3.2 x 2.5 crystal left of the IC: stand it up


def test_facing_order_keeps_the_crystal_tracks_from_crossing():
    # IC pins on its left edge: OSC_IN (pin 5) above OSC_OUT (pin 6); 4-pad crystal, signal pads diagonal
    ic = E.Geo("U", "u", "x", (-3, -3, 3, 3), [],
               [("5", -2.8, -0.25, 0.4, 0.3, "OSC_IN"), ("6", -2.8, 0.25, 0.4, 0.3, "OSC_OUT")])
    xt = E.Geo("Y", "y", "x", (-1.25, -1.6, 1.25, 1.6), [],
               [("1", 0.85, -1.1, 1.1, 1.0, "OSC_IN"), ("2", -0.85, -1.1, 1.1, 1.0, "GND"),
                ("3", -0.85, 1.1, 1.1, 1.0, "OSC_OUT"), ("4", 0.85, 1.1, 1.1, 1.0, "GND")])
    r = E.Rule("near", [1], (0, "5"), 5.0, extra={"facing": True})
    p = E.Placer([ic, xt], [r], (40, 40))
    pos = lambda rot: ([20, 15.0], [20, 20], [0, rot])
    # rot 0: near pad is OSC_IN (x 0.85) at the top, like its pin: the OSC_OUT stub leaves below it
    assert p.facing_order(r, pos(0), "l") == pytest.approx(0.25)    # centre line 0.25 mm off pin 6
    assert p.facing_order(r, pos(180), "l") == pytest.approx(1.25)  # mirrored: tracks cross
    assert p.facing_order(r, ([20, 15.0], [20, 20.25], [0, 0]), "l") == pytest.approx(0.0)


@needs_lib
def test_snap_relegalises_a_part_it_cannot_nudge_free():
    # rounding to the writer's grid used to leave tiny overlaps in dense clusters
    # (L433 dual_pt100 at a fixed 50×40 mm: every seed illegal by 0.02–0.14 mm²)
    cd, pin_net = _bm1()
    _, pl = E._setup(cd, pin_net, (60, 45), [], None, None)
    r = pl.anneal(1, 20000)
    assert r.legal, r.breakdown
    s = [list(r.x), list(r.y), list(r.r), list(r.edge), [0.0] * pl.n]
    small = sorted((i for i in range(pl.n) if not pl.g[i].edge and i not in pl.fixed),
                   key=lambda i: (pl.g[i].rect[2] - pl.g[i].rect[0]) * (pl.g[i].rect[3] - pl.g[i].rect[1]))
    a, b = small[0], small[1]
    s[0][a], s[1][a] = s[0][b] + 0.013, s[1][b] + 0.017      # on top of b and off the grid
    pl.snap(s)
    assert pl.violations(s) == {"overlap_mm2": 0.0, "outside_mm2": 0.0}
    assert all(abs(v / E.Placer.SNAP - round(v / E.Placer.SNAP)) < 1e-6 for v in s[0][a:a + 1] + s[1][a:a + 1])


@needs_lib
def test_high_voltage_pads_keep_other_parts_out():
    d = Design.load("examples/thermostat/design/thermostat.design.yaml")
    cd = Compiler().compile(d)
    pin_net = {(pr.ref, pr.pin): n for n, net in cd.board.nets.items() for pr in net.nodes}
    geos = {g.ref: g for g in E.build_geometry(cd, pin_net)}
    k = next(g for g in geos.values() if g.lib_id.startswith("Relay_THT:"))
    fp = load_footprint(k.lib_id)
    assert len(k.halo) == 3 and k.rect == fp.courtyard and not k.keepouts   # contacts only; rect unchanged
    # a 0603 resistor 2.5 mm from a contact pad edge is outside the courtyard but inside the 3 mm halo
    pad = next(p for p in fp.pads if p.number == "1")         # COM, on the relay's left edge (2 and 5 are the coil)
    r = E.Geo("R", "r", "x", (-0.8, -0.4, 0.8, 0.4), [], [])
    p = E.Placer([k, r], [], (60, 60))
    s = [[20.0, 20.0 + pad.at[0] - pad.size[0] / 2 - 2.5 - 0.8], [20.0, 20.0 + pad.at[1]], [0, 0], ["", ""], [0, 0]]
    assert E._overlap(p.rect(0, s), p.rect(1, s), p.GAP) <= 0 and p.pair_cost(0, 1, s) > 0
    assert p.radio == []                                     # a relay is not a radio module


@needs_lib
def test_switching_loop_counts_the_return_side():
    """The buck's HF input capacitor: standing on the VIN pin with its ground pad pointing away costs more than
    lying across VIN and PGND, though its VIN pad is just as near."""
    cd, pin_net = _bm1()
    geos, r = E.place(cd, pin_net, (50, 35), seeds=(1,), iters=30000)
    loop = next(x for x in r.rule_report if x["rule"] == "hot_loop")
    assert set(loop["gaps_mm"]) == {"C1", "C3"}
    assert max(loop["gaps_mm"]["C3"]) <= 1.5, loop       # was 0.75 / 2.12 when only the VIN side counted
