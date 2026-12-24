"""M3.1 routing: DSN class surgery, neckdown, and the full BM1 route (Freerouting + GND pour)."""
from pathlib import Path

import pytest

from hardforge.eda import kicad_cli
from hardforge.eda.kicad_lib import footprint_dir
from hardforge.route import freeroute

pcbnew = pytest.importorskip("pcbnew")
from hardforge.route import pcbops  # noqa: E402  (needs pcbnew)

BM1 = "examples/bm1_esp32s3_can/design/bm1.design.yaml"

DSN = """(pcb x
  (network
    (class kicad_default "/A" "unconnected-(J2-SBU1-PadA8)" /B
      (circuit
        (use_via "Via[0-1]_600:300_um")
      )
      (rule
        (width 200)
        (clearance 200)
      )
    )
    (class Power +3V3 GND VBUS
      (circuit
        (use_via "Via[0-1]_800:400_um")
      )
      (rule
        (width 500)
        (clearance 200)
      )
    )
  )
)
"""


def test_split_class_moves_nets_and_keeps_rules(tmp_path):
    p = tmp_path / "b.dsn"
    p.write_text(DSN)
    pcbops._split_class(str(p), ["GND"], "HF_POUR")
    pcbops._split_class(str(p), ["B", "VBUS"], "HF_CRIT")           # "/B" matches "B"
    t = p.read_text()
    assert t.count("(") == t.count(")")
    assert "(class Power +3V3\n" in t and "(class HF_POUR GND\n" in t
    assert '"unconnected-(J2-SBU1-PadA8)"' in t                    # a quoted name with "(" survives
    import re
    crit = dict(re.findall(r"\(class (HF_CRIT\d*) (\S+)\n", t))      # one class per source class
    assert sorted(crit.values()) == ["/B", "VBUS"] and len(crit) == 2
    vb = t[t.index(f"(class {next(k for k, v in crit.items() if v == 'VBUS')} VBUS"):]
    assert "(width 500)" in vb[:200] and "Via[0-1]_800:400_um" in vb[:200]


def test_trim_cuts_the_tail_of_a_needed_track(tmp_path):
    """A track joined part way by another one, its end hanging free: it cannot be removed (it carries the
    connection), so its tail is cut back to the joint. A track with both ends attached is left alone."""
    mm = pcbnew.FromMM
    b = pcbnew.BOARD()
    net = pcbnew.NETINFO_ITEM(b, "/A")
    b.Add(net)

    def pad(x, y):
        f = pcbnew.FOOTPRINT(b)
        f.SetPosition(pcbnew.VECTOR2I(mm(x), mm(y)))
        p = pcbnew.PAD(f)
        p.SetSize(pcbnew.F_Cu, pcbnew.VECTOR2I(mm(1), mm(1)))
        p.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
        p.SetLayerSet(p.SMDMask())
        p.SetPosition(f.GetPosition())
        f.Add(p)
        b.Add(f)
        p.SetNet(net)

    def track(x0, y0, x1, y1):
        t = pcbnew.PCB_TRACK(b)
        t.SetStart(pcbnew.VECTOR2I(mm(x0), mm(y0)))
        t.SetEnd(pcbnew.VECTOR2I(mm(x1), mm(y1)))
        t.SetWidth(mm(0.2))
        t.SetLayer(pcbnew.F_Cu)
        b.Add(t)
        t.SetNet(net)
        return str(t.m_Uuid.AsString())

    pad(0, 0)
    pad(5, 5)
    tail, branch = track(0, 0, 9, 0), track(5, 0, 5, 5)
    src, out = tmp_path / "a.kicad_pcb", tmp_path / "b.kicad_pcb"
    b.Save(str(src))
    assert freeroute._ops("clean", **{"in": str(src), "out": str(out), "only": [tail]})["dangling_removed"] == -1
    assert freeroute._ops("trim", **{"in": str(src), "out": str(out), "uuid": branch})["trimmed"] == 0
    assert not out.exists()
    r = freeroute._ops("trim", **{"in": str(src), "out": str(out), "uuid": tail})
    assert r["trimmed"] == 1 and r["cut_mm"] == pytest.approx(4)
    t = next(t for t in pcbnew.LoadBoard(str(out)).GetTracks() if str(t.m_Uuid.AsString()) == tail)
    assert sorted(pcbnew.ToMM(v.x) for v in (t.GetStart(), t.GetEnd())) == pytest.approx([0, 5])


@pytest.mark.slow
@pytest.mark.skipif(not (freeroute.available() and kicad_cli.available() and footprint_dir()),
                    reason="Freerouting, java or KiCad not installed")
def test_bm1_routes_without_open_connections(tmp_path, monkeypatch):
    from hardforge.place import flow
    intent = [{"type": "apart", "parts": ["buck.U", "uart.U"], "dmin": 8},
              {"type": "region", "parts": ["led.D", "led.R"], "frac": [0.5, 0.5, 1, 1]},
              {"type": "relative", "part": "can.R_TERM", "target": {"ref": "can.U"}, "dx": 0, "dy": 4, "tol": 3},
              {"type": "edge", "part": "usb.J", "side": "left", "rot": 90},          # dropped: LLM_COORDS
              {"type": "near", "part": "mcu.C_HF", "target": {"ref": "mcu.U", "pin": "3V"}, "dmax": 2}]
    # Freerouting varies run to run: BM1 ends at 0–1 open connection (each time somewhere else), about one run
    # in nine at 2 (23 Dec: 0, 0, 0, 0 here, one 2 on CI). One is tolerated and a worse run gets one more try;
    # two bad runs in a row are a regression. Copper errors never pass.
    root = tmp_path
    for attempt in range(2):
        tmp_path = root / f"try{attempt}"
        rep = flow.run(BM1, out_dir=tmp_path, size=(50, 35), rules=intent, route=True)
        rt = rep["routing"]
        assert rt["errors"] == 0, rt
        if rt["unconnected"] <= 1:
            break
    assert rt["unconnected"] <= 1, {k: rt.get(k) for k in ("unconnected", "open_connections", "finish", "variants")}
    assert set(rt["violations"]) <= {"lib_footprint_mismatch", "silk_edge_clearance"}, rt["violations"]
    assert rt["pour"][0]["vias"] > 10 and len(rt["variants"]) == len(freeroute.VARIANTS) and not rt["router_failed"]
    d = kicad_cli.pcb_drc(tmp_path / "bm1_esp32s3_can.routed.kicad_pcb")
    assert not d["schematic_parity"] and len(d["unconnected_items"]) == rt["unconnected"]
    assert rep["cad"]["status"] != "partial"     # the KiCad project ships either way
    if rt["unconnected"]:
        assert "fab" not in rep and rep["cad"]["note"]       # an open board never gets fab files
    else:
        fb = rep["fab"]                          # M3.2: manufacturing outputs from the routed board
        assert not fb["errors"], fb["errors"]
        assert fb["outline_mm"] == [50, 35] and fb["drill"]["hits"] == fb["drill"]["holes"] > 0
        assert len(fb["layers"]) == 9 and fb["placements"] >= 40 and fb["drc"]["errors"] == 0
        types = {w["type"] for w in fb["warnings"]}
        assert "CPL_ROTATION_UNVERIFIED" in types and "LCSC_MISSING" not in types    # library/lcsc.csv covers BM1
        # without the library's map every BOM line lacks its number: a warning plus the list to fill in
        from hardforge.fab import export as fx
        monkeypatch.setattr(fx, "LIBRARY_LCSC", tmp_path / "none.csv")
        bare = fx.export(tmp_path / "bm1_esp32s3_can.routed.kicad_pcb", tmp_path / "bare")
        w = next(w for w in bare["warnings"] if w["type"] == "LCSC_MISSING")
        assert w["lines"] == w["of"] > 0 and Path(w["todo"]).exists()
        for f in fb["files"].values():
            assert (tmp_path / "fab" / Path(f).name).stat().st_size > 0
    # M3.7 EMC checks ran on the routed board: return path of the USB pair, ESD distance at J2
    em = rep["emc"]
    assert not em.get("error") and em["total"] >= 8
    codes = {c["code"] for c in em["checks"]}
    assert {"RETURN_PATH", "ESD_DISTANCE", "EDGE_STITCH"} <= codes
    usb_esd = [c for c in em["checks"] if c["code"] == "ESD_DISTANCE" and c["net"].startswith("USB_D")]
    assert usb_esd and all(c["ok"] for c in usb_esd)                 # D3 sits at the USB connector
    assert not [c for c in em["checks"] if c["code"] == "ESD_DISTANCE" and c["pin"].startswith("JP")]
    # the antenna keep-out holds no copper
    b = pcbnew.LoadBoard(str(tmp_path / "bm1_esp32s3_can.routed.kicad_pcb"))
    ko = [z for z in b.Zones() if z.GetZoneName() == "antenna_keepout"]
    assert ko
    box = ko[0].GetBoundingBox()
    assert not [t for t in b.GetTracks() if box.Contains(t.GetPosition())]


def test_heat_zone_on_regulator_tab(tmp_path):
    from hardforge.circuit.compiler import Compiler, Design
    from hardforge.eda.kicad_pcb import load_fab, write_pcb
    from hardforge.place.spec import build_spec
    cd = Compiler().compile(Design.load("examples/thermostat/design/thermostat.design.yaml"))
    heat = [r for r in build_spec(cd)["rules"] if r["type"] == "heat" and r.get("copper_mm2")]
    assert [r["part"] for r in heat] == ["U1"]                         # AMS1117, 100 mm²
    pcb = tmp_path / "t.kicad_pcb"
    write_pcb(cd, pcb)
    rep = freeroute._ops("heat", **{"in": str(pcb), "out": str(tmp_path / "h.kicad_pcb"),
                                    "items": [{"ref": "U1", "mm2": 100}], "fab": load_fab("jlcpcb_2layer")})
    h = rep["heat"][0]
    assert h["net"] == "+3V3" and h["got_mm2"] > 50                  # the tab is VOUT


def test_cad_package(tmp_path):
    """KiCad project + STEP/GLB + PDFs + ODB++/IPC-2581 + netlists in one zip (renders skipped: slow)."""
    import zipfile
    from hardforge.circuit.compiler import Compiler, Design
    from hardforge.eda.kicad_pcb import write_pcb
    from hardforge.eda.kicad_sch import write_schematic
    from hardforge.fab.cad import package
    cd = Compiler().compile(Design.load("examples/thermostat/design/thermostat.design.yaml"))
    sch, pcb = tmp_path / "t.kicad_sch", tmp_path / "t.kicad_pcb"
    write_schematic(cd, sch)
    write_pcb(cd, pcb)
    rep = package(pcb, sch, tmp_path / "out", "thermostat", renders=False)
    assert rep["status"] != "partial", rep["warnings"]
    for k in ("step", "glb", "schematic_pdf", "board_pdf", "odb", "ipc2581", "netlist_kicadsexpr"):
        assert k in rep["files"], k
    names = zipfile.ZipFile(rep["zip"]).namelist()
    assert "thermostat-cad/kicad/thermostat.kicad_pro" in names
    assert "thermostat-cad/docs/thermostat-board.pdf" in names


def test_emc_checks_on_a_placed_board(tmp_path):
    """ESD distance and edge stitching work on any board; return path needs tracks (route test)."""
    from hardforge.circuit.compiler import Compiler, Design
    from hardforge.eda.kicad_pcb import write_pcb
    from hardforge.place.spec import build_spec
    from hardforge.route import emc
    cd = Compiler().compile(Design.load(BM1))
    pcb = tmp_path / "b.kicad_pcb"
    write_pcb(cd, pcb)
    crit = emc.critical_nets(build_spec(cd, (50, 35)), cd)
    assert {"USB_DP", "USB_DN", "CANH", "CANL"} <= set(crit) and any(n.endswith("SW") for n in crit)
    r = emc.check(pcb, crit)
    assert not r.get("error")
    esd = [c for c in r["checks"] if c["code"] == "ESD_DISTANCE"]
    assert {c["protector"] for c in esd} >= {"D3", "D4"}                  # USBLC6, NUP2105
    assert all(c["pin"].startswith(("J1.", "J2.")) for c in esd)          # JP1 is a jumper, not a connector
    st = next(c for c in r["checks"] if c["code"] == "EDGE_STITCH")
    assert not st["ok"] and len(st["sides"]) == 4                         # no pour, no vias yet


def test_high_voltage_class_and_check(tmp_path):
    """Relay contacts / mains terminal: a 3 mm net class (routing, pour, DRC) and the HV_CLEARANCE check."""
    import json
    from hardforge.circuit.compiler import Compiler, Design
    from hardforge.eda.kicad_pcb import write_pcb
    from hardforge.route import emc
    cd = Compiler().compile(Design.load("examples/thermostat/design/thermostat.design.yaml"))
    pcb = tmp_path / "t.kicad_pcb"
    r = write_pcb(cd, pcb)
    assert {n.lstrip("/") for n in r.hv} == {"HEATER_COM", "HEATER_NO", "HEATER_NC"} and set(r.hv.values()) == {3.0}
    pro = json.loads(pcb.with_suffix(".kicad_pro").read_text())
    hv = [c for c in pro["net_settings"]["classes"] if c["name"].startswith("HF_HV")]
    assert hv and hv[0]["clearance"] == 3.0 and hv[0]["track_width"] >= 0.35       # 1 A contact current
    pats = {p["pattern"]: p["netclass"] for p in pro["net_settings"]["netclass_patterns"]}
    com = next(n for n in r.hv if n.endswith("HEATER_COM"))
    assert pats[com].startswith("HF_HV")
    e = emc.check(pcb, [], hv=r.hv)
    hvc = [c for c in e["checks"] if c["code"] == "HV_CLEARANCE"]
    assert len(hvc) == 3 and all("too_close" in c for c in hvc)



def test_high_voltage_width_fits_terminal_pitch(tmp_path):
    """5 A contacts want 2.8 mm tracks, but a 5.08 mm terminal (2.6 mm pads) with 3 mm clearance only lets
    1.55 mm leave a pad: the HV class is capped there (widening after routing adds copper) and a warning says so."""
    import json
    import yaml
    from hardforge.circuit.compiler import Design, compile_design
    from hardforge.eda.kicad_pcb import write_pcb
    d = yaml.safe_load(open("examples/thermostat/design/thermostat.design.yaml").read())
    rly = next(b for b in d["blocks"].values() if b["block"] == "relay_lowside_npn")
    rly.setdefault("params", {})["i_contact"] = 5
    pcb = tmp_path / "t.kicad_pcb"
    r = write_pcb(compile_design(Design(**d)), pcb)
    hv = [c for c in json.loads(pcb.with_suffix(".kicad_pro").read_text())["net_settings"]["classes"]
          if c["name"].startswith("HF_HV")]
    assert hv and all(c["track_width"] == 1.55 and c["clearance"] == 3.0 for c in hv)
    assert any("narrowed to 1.55 mm" in w for w in r.warnings)
    assert all(c["width_mm"] == 2.8 for n, c in r.currents.items() if "HEATER" in n)   # widen target kept


def test_terminal_pins_swapped_to_untangle_relay_contacts():
    """terminal_3pin positions are interchangeable: after placement each contact net takes the terminal pin
    nearest its relay pad (shortest matching, no crossing), and the compiled design follows the board."""
    import math
    from itertools import permutations
    from hardforge.circuit.compiler import Compiler, Design
    from hardforge.eda.kicad_pcb import PcbWriter
    from hardforge.place.flow import apply_swaps
    cd = Compiler().compile(Design.load("examples/thermostat/design/thermostat.design.yaml"))
    w = PcbWriter(cd)
    w.place()
    j = next(r for r, p in cd.parts.items() if p.part == "Screw_Terminal_01x03")
    pins = [(j, n) for n in ("1", "2", "3")]
    xy = [w._pad_board_xy(*k) for k in pins]
    far = {n: [w._pad_board_xy(r, p) for (r, p), nn in w.pin_net.items() if nn == n and r != j]
           for n in {w.pin_net[k] for k in pins}}

    def cost(order):
        return sum(min(math.dist(xy[i], q) for q in far[n]) for i, n in enumerate(order))
    worst = max(permutations([w.pin_net[k] for k in pins]), key=cost)
    for k, n in zip(pins, worst):
        w.pin_net[k] = n
    before = {k: w.pin_net[k] for k in pins}
    swaps = w.swap_pins()
    after = [w.pin_net[k] for k in pins]
    assert swaps and cost(after) == min(cost(o) for o in permutations(after)) < cost(worst)
    # the compiled design (schematic source) gets the same exchange
    for net in cd.board.nets.values():
        for node in net.nodes:
            if node.ref == j:
                node.pin = next(p for (r, p), n in before.items() if n == net.name)
                node.function = f"Pin_{node.pin}"
    apply_swaps(cd, None, swaps)
    got = {(nd.ref, nd.pin): net.name for net in cd.board.nets.values() for nd in net.nodes if nd.ref == j}
    assert got == {k: w.pin_net[k] for k in pins} and all(nd.function == f"Pin_{nd.pin}"
                                                          for net in cd.board.nets.values() for nd in net.nodes
                                                          if nd.ref == j)

def test_crystal_check(tmp_path):
    import yaml
    from hardforge.circuit.compiler import Design, compile_design
    from hardforge.eda.kicad_pcb import write_pcb
    from hardforge.place.spec import build_spec
    from hardforge.route import emc
    d = yaml.safe_load(open("examples/thermostat/design/thermostat.design.yaml").read())
    d["blocks"]["xtal"] = {"block": "crystal_hse", "ports": {"GND": "GND"}}
    d["connections"].update({"HSE_IN": ["mcu.PD0", "xtal.XIN"], "HSE_OUT": ["mcu.PD1", "xtal.XOUT"]})
    cd = compile_design(Design(**d))
    assert {"HSE_IN", "HSE_OUT"} <= set(emc.critical_nets(build_spec(cd), cd))    # by the crystal, not the name
    pcb = tmp_path / "x.kicad_pcb"
    write_pcb(cd, pcb)
    c = [x for x in emc.check(pcb, [])["checks"] if x["code"] == "CRYSTAL"]
    assert len(c) == 1 and c[0]["part"].startswith("Y") and c[0]["ok"]              # no tracks yet


def test_crystal_keepout_rule_areas(tmp_path):
    """Track-only rule areas under the crystal: courtyard on the far layer, pad gaps on its own layer."""
    import yaml
    from hardforge.circuit.compiler import Design, compile_design
    from hardforge.eda.kicad_pcb import write_pcb
    d = yaml.safe_load(open("examples/thermostat/design/thermostat.design.yaml").read())
    d["blocks"]["xtal"] = {"block": "crystal_hse", "ports": {"GND": "GND"}}
    d["connections"].update({"HSE_IN": ["mcu.PD0", "xtal.XIN"], "HSE_OUT": ["mcu.PD1", "xtal.XOUT"]})
    pcb = tmp_path / "x.kicad_pcb"
    write_pcb(compile_design(Design(**d)), pcb)
    rects = pcbops.crystal_rects(pcbnew.LoadBoard(str(pcb)))
    assert rects and rects[0][0] == pcbnew.B_Cu and len(rects) >= 2
    dsn = tmp_path / "x.dsn"
    freeroute._ops("prepare", **{"in": str(pcb), "out": str(tmp_path / "p.kicad_pcb"), "dsn": str(dsn), "keepouts": []})
    assert dsn.read_text().count("wire_keepout") == len(rects)


def test_copper_strap_where_a_track_cannot_widen(tmp_path):
    """A 0.2 mm track with another net 0.5 mm to one side cannot grow to 1.5 mm; a same-net strap zone fills the
    free side and the report counts its effective width."""
    from hardforge.eda.kicad_lib import footprint_dir
    MM = pcbnew.FromMM
    b = pcbnew.BOARD()
    for (x0, y0, x1, y1) in ((0, 0, 40, 0), (40, 0, 40, 30), (40, 30, 0, 30), (0, 30, 0, 0)):
        e = pcbnew.PCB_SHAPE(b); e.SetShape(pcbnew.SHAPE_T_SEGMENT); e.SetLayer(pcbnew.Edge_Cuts)
        e.SetStart(pcbnew.VECTOR2I(MM(x0), MM(y0))); e.SetEnd(pcbnew.VECTOR2I(MM(x1), MM(y1))); b.Add(e)
    nets = {}
    for code, n in enumerate(("PWR", "SIG"), 1):
        b.Add(pcbnew.NETINFO_ITEM(b, n, code))
        nets[n] = b.FindNet(n)
    lib = str(footprint_dir() / "Connector_PinHeader_2.54mm.pretty")
    for i, (x, y, n) in enumerate(((5, 15, "PWR"), (35, 15, "PWR"), (20, 5, "SIG"))):   # a padless net is dropped on save
        fp = pcbnew.FootprintLoad(lib, "PinHeader_1x01_P2.54mm_Vertical")
        fp.SetReference(f"J{i + 1}"); fp.SetPosition(pcbnew.VECTOR2I(MM(x), MM(y))); b.Add(fp)
        for p in fp.Pads():
            p.SetNet(nets[n])

    def track(net, y, w, x0=5, x1=35):
        t = pcbnew.PCB_TRACK(b); t.SetLayer(pcbnew.F_Cu); t.SetWidth(MM(w)); t.SetNet(nets[net])
        t.SetStart(pcbnew.VECTOR2I(MM(x0), MM(y))); t.SetEnd(pcbnew.VECTOR2I(MM(x1), MM(y))); b.Add(t)
    track("PWR", 15, 0.2, 5, 20)
    track("PWR", 15, 0.2, 20, 35)              # two segments: their straps overlap → one zone (DRC: zones_intersect)
    track("SIG", 14.4, 0.2, 8, 32)             # 0.4 mm gap above, clear of the PWR pads: no room to widen in place
    src = tmp_path / "s.kicad_pcb"
    b.Save(str(src))
    w = {"PWR": {"target": 1.5, "need": 1.5}}
    args = {"in": str(src), "out": str(tmp_path / "w.kicad_pcb"), "widths": w, "keepouts": [], "clearance": 0.2, "edge": 0.3}
    off = freeroute._ops("widen", **args, straps=False)["nets"]["PWR"]
    on = freeroute._ops("widen", **args)["nets"]["PWR"]
    assert off["narrow_mm"] > 25 and off["strap_zones"] == 0
    assert on["strap_zones"] == 1 and on["narrow_mm"] == 0 and on["strap_min_mm"] >= 1.35
    z = [z for z in pcbnew.LoadBoard(str(tmp_path / "w.kicad_pcb")).Zones() if z.GetZoneName() == "strap_PWR"]
    assert len(z) == 1


def test_switch_node_length_and_vias(tmp_path):
    """The routed SW node of a converter block ('<inst>_<net>' on the board) is measured; > 8 mm or a via fails."""
    from hardforge.route.quality import switch_nodes
    pcb = tmp_path / "b.kicad_pcb"
    pcb.write_text('(kicad_pcb (net 0 "") (net 1 "/buck_SW") (net 2 "/bb_L2")'
                   ' (segment (start 0 0) (end 3 4) (width 0.5) (layer "F.Cu") (net 1))'
                   ' (segment (start 0 0) (end 9 0) (width 0.5) (layer "F.Cu") (net 2))'
                   ' (via (at 9 0) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net 2)))')
    rules = [{"type": "noisy", "net": "SW", "source": "block:buck"}, {"type": "noisy", "net": "L2", "source": "block:bb"},
             {"type": "noisy", "net": "NONE", "source": "block:x"}, {"type": "hot_loop", "parts": []}]
    r = {x["net"]: x for x in switch_nodes(pcb, rules)}
    assert r["buck_SW"] == {"net": "buck_SW", "length_mm": 5.0, "vias": 0, "limit_mm": 8.0, "ok": True}
    assert not r["bb_L2"]["ok"] and r["bb_L2"]["vias"] == 1 and len(r) == 2
    # SW also reaching the bootstrap cap and the ripple network (4 pads): two short branches allowed
    pad = '(pad "{n}" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net 1 "/buck_SW"))'
    pcb.write_text('(kicad_pcb (net 0 "") (net 1 "/buck_SW") (footprint "x" ' + " ".join(pad.format(n=k) for k in range(4))
                   + ') (segment (start 0 0) (end 12 0) (width 0.5) (layer "F.Cu") (net 1)))')
    sw = switch_nodes(pcb, rules[:1])[0]
    assert sw["limit_mm"] == 14.0 and sw["ok"]


def test_shave_narrows_one_segment_of_a_rounding_clearance_error(tmp_path):
    """Freerouting's 45° rounding leaves 0.1975 of 0.2 mm: only that segment is narrowed (0.2 → 0.191); a real
    clearance error (0.15 of 0.2) or a result under the fab minimum is left for the rip-up rounds."""
    from hardforge.route.freeroute import _shave
    seg = '(segment (start 0 0) (end 1 1) (width {w}) (layer "F.Cu") (net 1) (uuid "{u}"))'
    pcb = tmp_path / "b.kicad_pcb"
    pcb.write_text("(kicad_pcb " + seg.format(w=0.2, u="a") + seg.format(w=0.2, u="b") + seg.format(w=0.155, u="c") + ")")

    def viol(actual, u):
        return {"type": "clearance", "severity": "error",
                "description": f"Clearance violation (netclass 'Default' clearance 0.2000 mm; actual {actual} mm)",
                "items": [{"description": "Pad 1 [/X] of J1 on F.Cu", "pos": {"x": 0, "y": 0}},
                          {"description": "Track [/Y] on F.Cu, length 1 mm", "pos": {"x": 0, "y": 0}, "uuid": u}]}
    n = _shave(pcb, {"violations": [viol(0.1975, "a"), viol(0.15, "b"), viol(0.1975, "c")]}, 0.15)
    t = pcb.read_text()
    assert n == 1 and '(width 0.191) (layer "F.Cu") (net 1) (uuid "a")' in t
    assert '(width 0.2) (layer "F.Cu") (net 1) (uuid "b")' in t and "(width 0.155)" in t


def test_finish_resolves_board_items_by_uuid():
    # KiCad 10 dropped BOARD.GetItem; finish must still find the two ends of an open connection
    pcbnew = pytest.importorskip("pcbnew")
    from hardforge.route import finish
    b = pcbnew.BOARD()
    t = pcbnew.PCB_TRACK(b)
    b.Add(t)
    assert finish._item(b, t.m_Uuid.AsString()).m_Uuid.AsString() == t.m_Uuid.AsString()


def test_loop_strap_joins_capacitor_and_ic_ground(tmp_path):
    """A switching loop's capacitor gets a locked ground track to the IC's ground pad before routing; another
    net's pad on every way between them means no strap, not a short."""
    mm = pcbnew.FromMM

    def board(blocked, y=2.8):
        b = pcbnew.BOARD()
        nets = {n: pcbnew.NETINFO_ITEM(b, n) for n in ("GND", "/VIN", "/SW", "/X")}
        for n in nets.values():
            b.Add(n)

        def part(ref, pads):
            f = pcbnew.FOOTPRINT(b)
            f.SetReference(ref)
            b.Add(f)
            for k, (x, y, w, h, net) in enumerate(pads):
                p = pcbnew.PAD(f)
                p.SetNumber(str(k + 1))
                p.SetSize(pcbnew.F_Cu, pcbnew.VECTOR2I(mm(w), mm(h)))
                p.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
                p.SetLayerSet(p.SMDMask())
                p.SetPosition(pcbnew.VECTOR2I(mm(x), mm(y)))
                f.Add(p)
                p.SetNet(nets[net])
        part("U1", [(0, 0, 0.5, 2, "GND"), (1.27, 0, 0.5, 2, "/VIN"), (2.54, 0, 0.5, 2, "/SW")])
        part("C1", [(-0.3, y, 0.9, 0.9, "GND"), (1.3, y, 0.9, 0.9, "/VIN")])
        if blocked:
            part("R1", [(-0.2, 1.8, 2, 0.4, "/X"), (-6, 1.8, 0.4, 0.4, "/X")])
        p = tmp_path / f"b{blocked}.kicad_pcb"
        b.Save(str(p))
        return p

    out = tmp_path / "o.kicad_pcb"
    args = {"out": str(out), "net": "GND", "loops": [["C1", "U1"]]}
    r = freeroute._ops("loop_straps", **{"in": str(board(False)), **args})
    assert [(s["cap"], s["to"]) for s in r["straps"]] == [("C1", "U1.1")]
    tr = list(pcbnew.LoadBoard(str(out)).GetTracks())
    assert tr and all(t.IsLocked() and t.GetNetname() == "GND" for t in tr)
    assert freeroute._ops("loop_straps", **{"in": str(board(True)), **args})["straps"] == []
    # a capacitor further than STRAP_MAX gets none: a long strap took another net's way out (motor_driver)
    assert freeroute._ops("loop_straps", **{"in": str(board(False, pcbops.STRAP_MAX + 0.2)), **args})["straps"] == []
