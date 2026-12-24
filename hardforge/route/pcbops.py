"""Board operations that need KiCad's pcbnew module. Run as a script so a pcbnew crash or
its global state never touches the caller:

    python -m hardforge.route.pcbops <op> <json-args>

ops:
  prepare  in, out, dsn, keepouts, pour_net, critical   copper keep-outs (antenna, edge band, track-only areas
                                                         under crystals), Specctra DSN export
                                                         (pour net -> class HF_POUR, critical -> HF_CRIT)
  import   in, out, ses                                   apply a Freerouting session
  pour     in, out, net, keepouts, fab, targets, stitch  GND pour on both layers, vias for the
                                                         stranded targets, stitching vias
  ripup    in, out, nets, points, radius, keep             remove unlocked copper near failures
  clean    in, out                                        remove dangling track ends
  loop_straps  in, out, net, loops                        ground track from a switching loop's capacitor to its IC
  trim     in, out, uuid                                  cut a needed track back to its last connection
  lock     in, out                                        mark every track/via locked (fixed for the next pass)
  widen    in, out, widths, clearance, edge, keepouts      widen tracks of high-current nets where they
                                                         clear other copper (necks at fine pads stay)
Prints one JSON line with the result.
"""
from __future__ import annotations

import json
import math
import re
import sys

import pcbnew

MM = pcbnew.FromMM



def _no_fill(z, v: bool) -> None:
    """Keep-out of zone fills: SetDoNotAllowZoneFills in KiCad 10, SetDoNotAllowCopperPour before."""
    (getattr(z, "SetDoNotAllowZoneFills", None) or z.SetDoNotAllowCopperPour)(v)

def _cu(b) -> list:
    """Copper layers of the board, top to bottom (F.Cu, In1.Cu, ..., B.Cu)."""
    return list(b.GetEnabledLayers().CuStack())


def _rect_outline(o, x0, y0, x1, y1):
    o.NewOutline()
    for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
        o.Append(MM(x), MM(y))


def _keepouts(b, rects, name="antenna_keepout"):
    for (x0, y0, x1, y1) in rects:
        z = pcbnew.ZONE(b)
        z.SetIsRuleArea(True)
        z.SetDoNotAllowTracks(True); z.SetDoNotAllowVias(True); _no_fill(z, True)
        z.SetDoNotAllowPads(False); z.SetDoNotAllowFootprints(False)
        ls = pcbnew.LSET()
        for layer in _cu(b):
            ls.AddLayer(layer)
        z.SetLayerSet(ls)
        z.SetZoneName(name)
        _rect_outline(z.Outline(), x0, y0, x1, y1)
        b.Add(z)


def _split_class(dsn: str, nets: list[str], name: str) -> str:
    """Move nets into their own net class (copying the rules of the class they were in), so
    Freerouting can be told to ignore (-inc) or prefer them."""
    text = open(dsn).read()
    for m in list(re.finditer(r"\(class (\S+)", text))[::-1]:
        i = m.start()
        j, depth, quoted = i, 0, False
        while True:
            c = text[j]
            quoted ^= c == '"'
            if not quoted:
                depth += c == "("
                depth -= c == ")"
            j += 1
            if depth == 0:
                break
        blk = text[i:j]
        m_body = re.search(r"\n\s*\((circuit|rule)", blk)
        head_end = m_body.start() if m_body else len(blk) - 1
        head = re.findall(r'"[^"]*"|[^\s()]+', blk[:head_end])     # quoted names may hold "("
        members = head[2:]
        want = set(nets) | {"/" + n for n in nets}
        moved = [n for n in members if n.strip('"') in want]
        if not moved:
            continue
        rest = [n for n in members if n not in moved]
        body = blk[head_end:]
        cls = name if name not in text else f"{name}{sum(1 for _ in re.finditer(name, text)) + 1}"
        new = (f"(class {head[1]} {' '.join(rest)}{body}" if rest else "")
        new += f"\n    (class {cls} {' '.join(moved)}{body}"
        text = text[:i] + new + text[j:]
    open(dsn, "w").write(text)
    return text


NECK_MARGIN = 0.025


def _neckdown(dsn: str, b, min_width: float, clearance: float = 0.2, route_width: float | None = None) -> dict:
    """A trace must reach the centre of every pad of its net without touching the neighbour
    pads. Per class, cap the trace width at 2 * (gap - clearance), where gap is the distance
    from a pad's centre to the nearest other-net pad edge of the same footprint.
    A margin (NECK_MARGIN per side) keeps the cap off the exact clearance: at the limit itself
    Freerouting gave up on a SOT-563 pad (0.25 mm track, 0.2 mm clearance).
    Current classes (HF_I*) are routed at `route_width` and widened after routing (op widen):
    a wide class makes Freerouting give up on neighbouring nets."""
    minor: dict[str, float] = {}
    for fp in b.GetFootprints():
        pads = [p for p in fp.Pads() if p.GetDrillSizeX() == 0]
        for p in pads:
            if not p.GetNetname():
                continue
            pc = p.GetPosition()
            gap = 99.0
            for q in pads:
                if q is p or q.GetNetname() == p.GetNetname():
                    continue
                qc = q.GetPosition()
                d = pcbnew.ToMM(int(math.hypot(qc.x - pc.x, qc.y - pc.y)))
                gap = min(gap, d - pcbnew.ToMM(min(q.GetSizeX(), q.GetSizeY())) / 2)
            cap = 2 * (gap - clearance - NECK_MARGIN)
            minor[p.GetNetname()] = min(minor.get(p.GetNetname(), 99.0), cap)
    text, out = open(dsn).read(), {}

    def fix(m):
        blk = m.group(0)
        head = blk[:re.search(r"\n\s*\((circuit|rule)", blk).start()]
        nets = [n.strip('"') for n in re.findall(r'"[^"]*"|[^\s()]+', head)[2:]]
        cap = min([minor.get(n, 99.0) for n in nets] or [99.0])
        if route_width and re.match(r"\(class HF_I", blk):
            cap = min(cap, route_width)
        w = re.search(r"\(width ([\d.]+)\)", blk)
        if not w:
            return blk
        cur = float(w.group(1)) / 1000.0                       # DSN resolution: um
        if cap < cur:
            new = max(min_width, math.floor(cap * 20) / 20)
            out[re.match(r"\(class (\S+)", blk).group(1)] = [cur, new]
            blk = blk.replace(w.group(0), f"(width {new * 1000:g})")
        return blk

    text = re.sub(r"\(class \S+(?:\s+(?:\"[^\"]*\"|[^\s()]+))*\s*\n\s*\(circuit.*?\(rule.*?\)\s*\)\s*\)",
                  fix, text, flags=re.S)
    open(dsn, "w").write(text)
    return out


XTAL_FP = re.compile(r"Crystal|XTAL|Resonator", re.I)


def crystal_rects(b, clearance=0.2, only=None, own_layer=True):
    """Copper areas under a crystal where no foreign track may run (EMC CRYSTAL): the whole courtyard on
    the next copper layer (none when that is a plane), and on the crystal's own layer the gap between its pads (the pads themselves and the
    tracks leaving them stay reachable). Returns [(layer, x0, y0, x1, y1)] in mm."""
    out = []
    for f in b.GetFootprints():
        if not XTAL_FP.search(f.GetFPID().GetLibItemName().wx_str()) or (only and f.GetReference() != only):
            continue
        side = f.GetLayer()
        cy = f.GetCourtyard(pcbnew.B_CrtYd if side == pcbnew.B_Cu else pcbnew.F_CrtYd)
        bb = cy.BBox() if cy.OutlineCount() else f.GetBoundingBox(False)
        X0, Y0, X1, Y1 = (pcbnew.ToMM(v) for v in (bb.GetLeft(), bb.GetTop(), bb.GetRight(), bb.GetBottom()))
        cx, cy_ = pcbnew.ToMM(f.GetPosition().x), pcbnew.ToMM(f.GetPosition().y)
        pads = []
        for p in f.Pads():
            r = p.GetBoundingBox()
            pads.append(tuple(pcbnew.ToMM(v) for v in (r.GetLeft(), r.GetTop(), r.GetRight(), r.GetBottom())))
        stack = _cu(b)
        far = stack[1] if side == stack[0] else stack[-2]          # the copper layer next to the crystal
        if b.GetLayerType(far) != pcbnew.LT_POWER:                 # a plane in between shields the rest
            out.append((far, X0, Y0, X1, Y1))
        if not own_layer:
            continue
        left, right = [q[2] for q in pads if q[2] < cx], [q[0] for q in pads if q[0] > cx]
        top, bottom = [q[3] for q in pads if q[3] < cy_], [q[1] for q in pads if q[1] > cy_]
        if left and right and min(right) - max(left) > 2 * clearance + 0.05:      # strip between the columns
            out.append((side, max(left) + clearance, Y0, min(right) - clearance, Y1))
        if top and bottom and min(bottom) - max(top) > 2 * clearance + 0.05:      # strip between the rows
            out.append((side, X0, max(top) + clearance, X1, min(bottom) - clearance))
    return out


def _rect_minus(r, c):
    """Axis-aligned rectangle r minus rectangle c → up to four rectangles (x0, y0, x1, y1)."""
    x0, y0, x1, y1 = r
    cx0, cy0, cx1, cy1 = max(c[0], x0), max(c[1], y0), min(c[2], x1), min(c[3], y1)
    if cx0 >= cx1 or cy0 >= cy1:
        return [r]
    out = [(x0, y0, x1, cy0), (x0, cy1, x1, y1), (x0, cy0, cx0, cy1), (cx1, cy0, x1, cy1)]
    return [q for q in out if q[2] - q[0] > 0.05 and q[3] - q[1] > 0.05]


def crystal_stubs(b, check=True):
    """Fixed tracks for a crystal whose two signal pads sit diagonally (4-pad SMD): the far pad would only be
    reachable around the outside of the pad-gap keep-out (vias, ~4 mm extra). The stub runs from the far pad
    along its column to the centre line, then straight between the near pads to the courtyard edge facing the
    MCU, then 45° onto the MCU pin's line and into the pin: a whole fixed connection (a dangling end is
    neither picked up by Freerouting nor kept by the clean-up). Returns [(footprint ref, layer, [(x, y), ...] mm,
    width mm, corridor rectangles mm, net)]; a crystal whose stub would break a clearance gets none (check=False:
    the geometry alone, to recognise stubs already on the board)."""
    from hardforge.place.spec import is_ground
    out = []
    for f in b.GetFootprints():
        if not XTAL_FP.search(f.GetFPID().GetLibItemName().wx_str()) or len(f.Pads()) != 4:
            continue
        sig = [p for p in f.Pads() if p.GetNetCode() > 0 and not is_ground(p.GetNetname())]
        if len(sig) != 2 or len({p.GetNetCode() for p in sig}) != 2:
            continue
        ic = {}
        for g in b.GetFootprints():
            if g.GetReference() == f.GetReference():
                continue
            for q in g.Pads():
                for p in sig:
                    if q.GetNetCode() == p.GetNetCode() and len(g.Pads()) > ic.get(p.GetNumber(), (0, None))[0]:
                        ic[p.GetNumber()] = (len(g.Pads()), q)
        if len(ic) != 2:
            continue
        pos = lambda it: (pcbnew.ToMM(it.GetPosition().x), pcbnew.ToMM(it.GetPosition().y))
        cx, cy = pos(f)
        d = lambda p: math.dist(pos(p), pos(ic[p.GetNumber()][1]))
        near, far = sorted(sig, key=d)
        mx, my = pos(ic[near.GetNumber()][1])
        ax = 0 if abs(cx - mx) >= abs(cy - my) else 1          # axis from the MCU pin to the crystal
        sgn = 1 if (mx, my)[ax] > (cx, cy)[ax] else -1          # towards the MCU
        nc, fc = pos(near), pos(far)
        if abs(nc[0] - fc[0]) < 0.3 or abs(nc[1] - fc[1]) < 0.3:   # not diagonal: both pads reachable
            continue
        if (nc[ax] - fc[ax]) * sgn <= 0:                     # the near pad must be on the MCU side
            continue
        cy_ = f.GetCourtyard(pcbnew.B_CrtYd if f.GetLayer() == pcbnew.B_Cu else pcbnew.F_CrtYd)
        bb = cy_.BBox() if cy_.OutlineCount() else f.GetBoundingBox(False)
        edge = pcbnew.ToMM((bb.GetRight() if sgn > 0 else bb.GetLeft()) if ax == 0 else
                           (bb.GetBottom() if sgn > 0 else bb.GetTop()))
        mid = (cx, cy)[1 - ax]
        px, py = pos(ic[far.GetNumber()][1])                    # the MCU pin of the far net
        pu, pv = (px, py)[ax], (px, py)[1 - ax]
        jog = edge + sgn * abs(pv - mid)                        # 45° from the courtyard edge to the pin's line
        if (pu - jog) * sgn < 0:
            continue
        uv = lambda u, v: (u, v) if ax == 0 else (v, u)         # noqa: E731
        pts = [fc, uv(fc[ax], mid), uv(edge, mid), uv(jog, pv), (px, py)]
        pts = [q for k, q in enumerate(pts) if k == 0 or math.dist(q, pts[k - 1]) > 0.001]   # no zero-length jog
        layer = f.GetLayer()
        width = pcbnew.ToMM(b.GetDesignSettings().GetCurrentTrackWidth())     # the netclass API is not wrapped
        clr = pcbnew.ToMM(far.GetOwnClearance(layer))
        segs = []
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            t = pcbnew.PCB_TRACK(b)
            t.SetStart(pcbnew.VECTOR2I(MM(x0), MM(y0))); t.SetEnd(pcbnew.VECTOR2I(MM(x1), MM(y1)))
            t.SetWidth(MM(width)); t.SetLayer(layer); t.SetNet(far.GetNet())
            segs.append(t)
        others = [q for g in b.GetFootprints() for q in g.Pads()] + \
            [t for t in b.GetTracks() if not is_ground(t.GetNetname())]   # ground fanout gives way (prepare)
        hit = check and any(q.GetNetCode() != far.GetNetCode() and q.IsOnLayer(layer)
                  and q.GetEffectiveShape(layer).Collide(t.GetEffectiveShape(layer), MM(clr))
                  for q in others for t in segs)
        if hit:
            continue
        h = width / 2 + clr
        corr = [(min(a[0], c[0]) - h, min(a[1], c[1]) - h, max(a[0], c[0]) + h, max(a[1], c[1]) + h)
                for a, c in zip(pts, pts[1:])]
        out.append((f.GetReference(), layer, pts, width, corr, far.GetNet()))
    return out


def _clear_ground_fanout(b, layer, pts, width, net):
    """Remove ground fanout copper (via + short track next to a crystal ground pad) in a stub's way: the
    ground pour still connects that pad."""
    from hardforge.place.spec import is_ground
    clr = MM(0.2)
    segs = [pcbnew.SEG(pcbnew.VECTOR2I(MM(x0), MM(y0)), pcbnew.VECTOR2I(MM(x1), MM(y1)))
            for (x0, y0), (x1, y1) in zip(pts, pts[1:])]
    for t in list(b.GetTracks()):
        if not is_ground(t.GetNetname()) or not t.IsOnLayer(layer):
            continue
        sh = t.GetEffectiveShape(layer)
        if any(sh.Collide(sg, MM(width) // 2 + clr) for sg in segs):
            b.Delete(t)                        # Remove() leaves the SWIG proxies of the board inconsistent


def _add_stub(b, layer, pts, width, net):
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        t = pcbnew.PCB_TRACK(b)
        t.SetStart(pcbnew.VECTOR2I(MM(x0), MM(y0))); t.SetEnd(pcbnew.VECTOR2I(MM(x1), MM(y1)))
        t.SetWidth(MM(width)); t.SetLayer(layer); t.SetNet(net); t.SetLocked(True)
        b.Add(t)


def _crystal_keepouts(b, own_layer=True, stubs=()):
    """Track-only rule areas: the ground pour and stitching vias still go under the crystal. A crystal stub's
    corridor, and any track already on the board (ground fanout), is cut out of the areas on its layer."""
    rects = []
    for layer, *r in crystal_rects(b, own_layer=own_layer):
        pieces = [tuple(r)]
        cuts = [c for _, sl, _, _, corr, _ in stubs if sl == layer for c in corr]
        for t in b.GetTracks():                # copper already there (ground fanout stubs): cut around it
            if t.Type() == pcbnew.PCB_TRACE_T and t.GetLayer() == layer:
                bb, h = t.GetBoundingBox(), 0.05
                cuts.append((pcbnew.ToMM(bb.GetLeft()) - h, pcbnew.ToMM(bb.GetTop()) - h,
                             pcbnew.ToMM(bb.GetRight()) + h, pcbnew.ToMM(bb.GetBottom()) + h))
        for c in cuts:
            pieces = [q for p in pieces for q in _rect_minus(p, c)]
        rects += [(layer, *q) for q in pieces]
    for layer, x0, y0, x1, y1 in rects:
        z = pcbnew.ZONE(b)
        z.SetIsRuleArea(True)
        z.SetDoNotAllowTracks(True); z.SetDoNotAllowVias(False); _no_fill(z, False)
        z.SetDoNotAllowPads(False); z.SetDoNotAllowFootprints(False)
        z.SetLayer(layer)
        z.SetZoneName("crystal_keepout")
        _rect_outline(z.Outline(), x0, y0, x1, y1)
        b.Add(z)


CLEARANCE_MARGIN = 0.0     # mm; 0.005 removed a 0.1975 mm rounding gap on the gateway but BM1 (tight 0.5 mm
                           # pitch) then left 3 connections open in 3 of 3 runs vs 0–1 without: off by default


def _clearance_margin(dsn: str, mm: float) -> None:
    """Route a hair above every class clearance so the result still passes KiCad's DRC at the exact value."""
    if mm <= 0:
        return
    text = open(dsn).read()
    text = re.sub(r"\(clearance (\d+(?:\.\d+)?)\)", lambda m: f"(clearance {float(m.group(1)) + mm * 1000:g})", text)
    open(dsn, "w").write(text)


def prepare(a):
    b = pcbnew.LoadBoard(a["in"])
    if not any(z.GetZoneName() in ("antenna_keepout", "edge_keepout") for z in b.Zones()):
        _keepouts(b, a.get("keepouts") or [])
        mode = a.get("crystal", "full")
        if mode in ("full", "far"):
            stubs = crystal_stubs(b) if mode == "full" else []
            for _, layer, pts, width, _, net in stubs:
                _clear_ground_fanout(b, layer, pts, width, net)
                _add_stub(b, layer, pts, width, net)
            _crystal_keepouts(b, own_layer=mode == "full", stubs=stubs)
        e = float(a.get("edge_clearance", 0.3)) + 0.05     # Freerouting only keeps the class clearance
        if e > 0:
            bb = b.GetBoardEdgesBoundingBox()
            x0, y0, x1, y1 = (pcbnew.ToMM(v) for v in (bb.GetLeft(), bb.GetTop(), bb.GetRight(), bb.GetBottom()))
            band = [(x0, y0, x1, y0 + e), (x0, y1 - e, x1, y1), (x0, y0, x0 + e, y1), (x1 - e, y0, x1, y1)]
            _keepouts(b, band, name="edge_keepout")
    b.Save(a["out"])
    ok = pcbnew.ExportSpecctraDSN(b, a["dsn"])
    _clearance_margin(a["dsn"], float(a.get("clearance_margin", CLEARANCE_MARGIN)))
    if a.get("pour_net"):
        _split_class(a["dsn"], [a["pour_net"]], "HF_POUR")
    if a.get("critical"):
        _split_class(a["dsn"], a["critical"], "HF_CRIT")
    necked = _neckdown(a["dsn"], b, float(a.get("min_width", 0.15)), route_width=a.get("route_width"))
    classes = re.findall(r"\(class (\S+)", open(a["dsn"]).read())
    return {"ok": bool(ok), "classes": classes, "necked": necked}


def do_import(a):
    b = pcbnew.LoadBoard(a["in"])
    ok = pcbnew.ImportSpecctraSES(b, a["ses"])
    items = list(b.GetTracks())
    stubs = [t for t in items if t.Type() == pcbnew.PCB_TRACE_T and t.GetLength() < MM(0.01)]
    n_tracks = sum(1 for t in items if t.Type() == pcbnew.PCB_TRACE_T) - len(stubs)
    n_vias = sum(1 for t in items if t.Type() == pcbnew.PCB_VIA_T)
    for t in stubs:                            # Freerouting leaves zero-length stubs at some pads
        b.Remove(t)
    # a via that went through Freerouting can come back with its padstack's diameter but its net
    # class's drill (0.6 / 0.4 mm): shrink the drill so the ring meets the fab minimum
    ring, min_drill = float(a.get("min_annular", 0.15)), float(a.get("min_drill", 0.3))
    fixed_vias = 0
    for t in items:
        if t.Type() == pcbnew.PCB_VIA_T:
            w, dr = pcbnew.ToMM(t.GetWidth(pcbnew.F_Cu)), pcbnew.ToMM(t.GetDrillValue())
            if (w - dr) / 2 < ring - 1e-6 and w - 2 * ring >= min_drill - 1e-6:
                t.SetDrill(MM(round(w - 2 * ring, 3)))
                fixed_vias += 1
    b.Save(a["out"])
    return {"ok": bool(ok), "tracks": n_tracks, "vias": n_vias, "stubs_removed": len(stubs),
            "vias_drill_fixed": fixed_vias}


def clean(a):
    """One cleaning round in its own process (see _clean_dangling); saves only on a change."""
    b = pcbnew.LoadBoard(a["in"])
    n, uuids = _clean_dangling(b, a.get("keep_net"), a.get("only"))
    if n > 0:
        b.Save(a["out"])
    return {"ok": n >= 0, "dangling_removed": n, "candidates": uuids}


def _clean_dangling(b, keep_net: str | None = None, only: list | None = None) -> tuple[int, list[str]]:
    """One round of removing track segments with a dangling end (left by rip-up and
    Freerouting). Returns the number removed, or -1 when that would open a connection (the
    board must then not be saved). One round per process: pcbnew's SWIG proxies corrupt after
    a second round of Remove in the same process."""
    b.BuildConnectivity()
    conn = b.GetConnectivity()
    base = conn.GetUnconnectedCount(True)
    cands = [t for t in b.GetTracks() if t.Type() == pcbnew.PCB_TRACE_T and conn.TestTrackEndpointDangling(t, False)]
    cands += _dangling_vias(b, {str(t.m_Uuid.AsString()) for t in cands}, keep_net)
    if only is not None:                        # retry a subset after a round that opened a connection
        cands = [t for t in cands if str(t.m_Uuid.AsString()) in set(only)]
    uuids = [str(t.m_Uuid.AsString()) for t in cands]
    for t in cands:
        b.Remove(t)
    b.BuildConnectivity()
    return (-1 if b.GetConnectivity().GetUnconnectedCount(True) > base else len(cands)), uuids


def trim(a):
    """Cut the free tail off a dangling track that cannot be removed because it carries a connection: another
    track joins it part way, or it runs through a pad and out the other side. The free end moves back to the last
    connection on the track; nothing is saved when that would open a connection."""
    b = pcbnew.LoadBoard(a["in"])
    t = _by_uuid(b, a["uuid"])
    if t is None or t.Type() != pcbnew.PCB_TRACE_T:
        return {"ok": False, "trimmed": 0}
    b.BuildConnectivity()
    base = b.GetConnectivity().GetUnconnectedCount(True)
    p0, p1 = t.GetStart(), t.GetEnd()
    dx, dy = p1.x - p0.x, p1.y - p0.y
    len2 = float(dx * dx + dy * dy)
    if not len2:
        return {"ok": False, "trimmed": 0}

    def at(s):
        return pcbnew.VECTOR2I(int(round(p0.x + s * dx)), int(round(p0.y + s * dy)))

    def along(v):
        return max(0.0, min(1.0, ((v.x - p0.x) * dx + (v.y - p0.y) * dy) / len2))

    layer, net, uuid = t.GetLayer(), t.GetNetCode(), str(t.m_Uuid.AsString())
    joints = []                                # where along the track (0..1) something of its net is attached
    for o in list(b.GetTracks()) + list(b.GetPads()):
        if o.GetNetCode() != net or not o.IsOnLayer(layer) or str(o.m_Uuid.AsString()) == uuid:
            continue
        joints += [s for s in (0.0, 1.0) if o.HitTest(at(s))]
        for q in ((o.GetStart(), o.GetEnd()) if o.Type() == pcbnew.PCB_TRACE_T else (o.GetPosition(),)):
            s = along(q)
            if t.HitTest(q) or (o.Type() != pcbnew.PCB_TRACE_T and o.HitTest(at(s))):
                joints.append(s)
    lo, hi = (min(joints), max(joints)) if joints else (0.0, 0.0)
    if hi <= lo or (lo == 0.0 and hi == 1.0):   # no two separate joints, or no free end
        return {"ok": False, "trimmed": 0}
    start, end = at(lo), at(hi)
    t.SetStart(start)
    t.SetEnd(end)
    b.BuildConnectivity()
    if b.GetConnectivity().GetUnconnectedCount(True) > base:
        return {"ok": False, "trimmed": 0}
    b.Save(a["out"])
    return {"ok": True, "trimmed": 1, "cut_mm": round(pcbnew.ToMM(int(len2 ** 0.5 * (1 - hi + lo))), 3)}


STRAP_WIDTHS = (0.5, 0.35, 0.25)
STRAP_MAX = 3.0          # mm: the nearest capacitor; a longer one (motor_driver's bulk cap, 4.6) took another net's way out,
                         # which then crossed under the switch node


def loop_straps(a):
    """Before routing: a short fixed ground track from each switching-loop capacitor's ground pad to the IC's
    nearest ground pad (straight, or one 45 degree bend), so that no other track, usually the supply feeding the
    pin, runs between the two and cuts the loop's return on the component side. Skipped where it does not fit."""
    b = pcbnew.LoadBoard(a["in"])
    fps = {f.GetReference(): f for f in b.GetFootprints()}
    clr = MM(float(a.get("clearance", 0.2)))
    hard = [(p, p.GetEffectiveShape(pcbnew.F_Cu)) for p in b.GetPads() if p.IsOnLayer(pcbnew.F_Cu)]
    hard += [(t, t.GetEffectiveShape(pcbnew.F_Cu)) for t in b.GetTracks() if t.IsOnLayer(pcbnew.F_Cu)]
    rects = [tuple(MM(v) for v in r) for r in a.get("keepouts") or []]
    done = []

    def clear(pts, w, net):
        for p, q in zip(pts, pts[1:]):
            sg = pcbnew.SEG(p, q)
            if any(o.GetNetCode() != net and sh.Collide(sg, w // 2 + clr) for o, sh in hard):
                return False
            if any(max(p.x, q.x) > r[0] and min(p.x, q.x) < r[2] and max(p.y, q.y) > r[1] and min(p.y, q.y) < r[3]
                   for r in rects):
                return False
        return True

    for refs in a.get("loops") or []:
        parts = [fps[r] for r in refs if r in fps and not fps[r].IsFlipped()]
        ics = [f for f in parts if len({p.GetNumber() for p in f.Pads() if p.GetNumber()}) > 2]
        for f in parts:
            pads = list(f.Pads())
            if len(pads) != 2:
                continue
            for c in [p for p in pads if p.GetNetname().lstrip("/") == a["net"].lstrip("/")]:
                net, s = c.GetNetCode(), c.GetPosition()
                ends = [q for u in ics for q in u.Pads() if q.GetNetCode() == net and q.IsOnLayer(pcbnew.F_Cu)]
                near = sorted(((q.GetPosition() - s).EuclideanNorm(), k) for k, q in enumerate(ends))
                for dist, k in near[:1]:
                    if dist > MM(STRAP_MAX):
                        break
                    e = ends[k].GetPosition()
                    dx, dy = e.x - s.x, e.y - s.y
                    m = min(abs(dx), abs(dy))
                    sx, sy = (1 if dx > 0 else -1), (1 if dy > 0 else -1)
                    V = pcbnew.VECTOR2I
                    ways = [[s, V(s.x + sx * m, s.y + sy * m), e], [s, V(e.x - sx * m, e.y - sy * m), e], [s, e]]
                    hit = next(((w, pts) for w in STRAP_WIDTHS for pts in ways if clear(pts, MM(w), net)), None)
                    if hit is None:
                        continue
                    w, pts = hit
                    for p, q in zip(pts, pts[1:]):
                        if p == q:
                            continue
                        t = pcbnew.PCB_TRACK(b)
                        t.SetStart(p); t.SetEnd(q); t.SetWidth(MM(w)); t.SetLayer(pcbnew.F_Cu)
                        t.SetNetCode(net); t.SetLocked(True)
                        b.Add(t)
                    done.append({"cap": f.GetReference(), "to": f"{ends[k].GetParentFootprint().GetReference()}."
                                 f"{ends[k].GetNumber()}", "mm": round(pcbnew.ToMM(int(dist)), 2), "width": w})
    b.Save(a["out"])
    return {"ok": True, "straps": done}


def _by_uuid(b, uuid: str):
    return next((t for t in b.GetTracks() if str(t.m_Uuid.AsString()) == uuid), None)


def _dangling_vias(b, removed: set, keep_net: str | None = None) -> list:
    """Signal vias whose copper reaches at most one layer once `removed` tracks (uuids) are gone
    (rip-up or the dangling-track cleanup leaves them behind). Vias on the pour net or on a net
    with a zone belong to the pour and stay."""
    zone_nets = {z.GetNetCode() for z in b.Zones() if not z.GetIsRuleArea()}
    tracks = [t for t in b.GetTracks() if t.Type() == pcbnew.PCB_TRACE_T
              and str(t.m_Uuid.AsString()) not in removed]
    pads = [p for p in b.GetPads()]
    out = []
    for v in b.GetTracks():
        if v.Type() != pcbnew.PCB_VIA_T or v.GetNetCode() in zone_nets or v.GetNetname() == keep_net \
                or v.GetNetCode() <= 0:
            continue
        pos, r = v.GetPosition(), v.GetWidth(pcbnew.F_Cu) // 2
        layers = {t.GetLayer() for t in tracks if t.GetNetCode() == v.GetNetCode()
                  and any((e - pos).EuclideanNorm() <= r for e in (t.GetStart(), t.GetEnd()))}
        for p in pads:
            if p.GetNetCode() == v.GetNetCode() and p.HitTest(pos):
                layers |= {L for L in _cu(b) if p.IsOnLayer(L)}
        if len(layers) < 2:
            out.append(v)
    return out


def lock(a):
    b = pcbnew.LoadBoard(a["in"])
    for t in b.GetTracks():
        t.SetLocked(bool(a.get("value", True)))
    b.Save(a["out"])
    return {"ok": True}


def _pour_zones(b, net, clearance, rects):
    bb = b.GetBoardEdgesBoundingBox()
    x0, y0, x1, y1 = (pcbnew.ToMM(v) for v in (bb.GetLeft(), bb.GetTop(), bb.GetRight(), bb.GetBottom()))
    for layer in _cu(b):              # 4 layers: In1.Cu is the plane (power layer, no tracks), In2.Cu a pour
        z = pcbnew.ZONE(b)
        z.SetLayer(layer); z.SetNet(net)
        _rect_outline(z.Outline(), x0, y0, x1, y1)
        z.SetLocalClearance(MM(clearance)); z.SetMinThickness(MM(0.2))
        z.SetPadConnection(pcbnew.ZONE_CONNECTION_FULL)
        plane = b.GetLayerType(layer) == pcbnew.LT_POWER
        z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_NEVER if plane else pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
        z.SetZoneName(f"pour_{net.GetNetname()}")
        b.Add(z)


def _fill(b):
    pcbnew.ZONE_FILLER(b).Fill(b.Zones())
    b.BuildConnectivity()


def _free(b, shape_items, via, clearance):
    """True if the candidate via clears every copper item of another net on every copper layer."""
    vnet = via.GetNetCode()
    for layer in _cu(b):
        vs = via.GetEffectiveShape(layer)
        for it, need in shape_items:
            if it.GetNetCode() == vnet and need == 0:
                continue
            if not it.IsOnLayer(layer):
                continue
            if vs.Collide(it.GetEffectiveShape(layer), MM(need if need else clearance)):
                return False
    return True


def _in_rects(x, y, rects, m=0.0):
    return any(r[0] - m <= x <= r[2] + m and r[1] - m <= y <= r[3] + m for r in rects)


def pour(a):
    b = pcbnew.LoadBoard(a["in"])
    fab = a.get("fab") or {}
    rules = fab.get("rules", {})
    nc = fab.get("netclasses", {}).get("Default", {})          # smallest standard via fits tight spots
    clearance = float(nc.get("clearance", 0.2))
    via_d, via_drill = float(nc.get("via_diameter", 0.6)), float(nc.get("via_drill", 0.3))
    edge = float(rules.get("min_copper_edge_clearance", 0.3)) + 0.25   # outline width + margin
    hole_gap = float(rules.get("min_hole_to_hole", 0.5))
    rects = [tuple(r) for r in (a.get("keepouts") or [])]
    net = b.FindNet(a.get("net", "GND"))
    if net is None:
        return {"ok": False, "error": f"net {a.get('net')} not found"}
    bb = b.GetBoardEdgesBoundingBox()
    bx0, by0, bx1, by1 = (pcbnew.ToMM(v) for v in (bb.GetLeft(), bb.GetTop(), bb.GetRight(), bb.GetBottom()))
    track_w = float(fab.get("netclasses", {}).get("Default", {}).get("track_width", 0.2))
    vias_added, tracks_added = [], 0

    def items():
        out = [(p, 0) for p in b.GetPads()]
        out += [(t, 0) for t in b.GetTracks()]
        return out

    def drills():
        out = [(pcbnew.ToMM(t.GetPosition().x), pcbnew.ToMM(t.GetPosition().y), pcbnew.ToMM(t.GetDrillValue()))
               for t in b.GetTracks() if t.Type() == pcbnew.PCB_VIA_T]
        out += [(pcbnew.ToMM(p.GetPosition().x), pcbnew.ToMM(p.GetPosition().y), pcbnew.ToMM(p.GetDrillSizeX()))
                for p in b.GetPads() if p.GetDrillSizeX() > 0]
        return out

    island_vias = 0

    def try_via(px, py, pad=None, rings=(0.0,) + tuple(round(0.7 + 0.25 * i, 2) for i in range(14)), where=None):
        holes = drills()
        its = items()
        for r in rings:
            na = 1 if r == 0 else max(12, int(2 * math.pi * r / 0.35))
            for k in range(na):
                ang = 2 * math.pi * k / na
                x, y = px + r * math.cos(ang), py + r * math.sin(ang)
                if not (bx0 + edge + via_d / 2 <= x <= bx1 - edge - via_d / 2 and
                        by0 + edge + via_d / 2 <= y <= by1 - edge - via_d / 2):
                    continue
                if _in_rects(x, y, rects, via_d / 2 + clearance):
                    continue
                if where is not None and not where(x, y):
                    continue
                if any(math.hypot(x - hx, y - hy) < (via_drill + hd) / 2 + hole_gap for hx, hy, hd in holes):
                    continue
                v = pcbnew.PCB_VIA(b)
                v.SetPosition(pcbnew.VECTOR2I(MM(x), MM(y)))
                v.SetWidth(MM(via_d)); v.SetDrill(MM(via_drill)); v.SetNet(net)
                if pad is not None and r == 0.0:
                    continue                     # never drill inside an SMD pad
                ok = _free(b, [(it, max(clearance, pcbnew.ToMM(it.GetOwnClearance(pcbnew.F_Cu))))
                               for it, _ in its if it.GetNetCode() != net.GetNetCode()], v, clearance)
                if not ok:
                    continue
                seg = None
                if pad is not None:
                    # the stub to the via may not cut through a keep-out either (antenna corner)
                    sx, sy = pcbnew.ToMM(pad.GetPosition().x), pcbnew.ToMM(pad.GetPosition().y)
                    n = max(2, int(math.hypot(x - sx, y - sy) / 0.1))
                    if any(_in_rects(sx + (x - sx) * t / n, sy + (y - sy) * t / n, rects, track_w / 2 + 0.02)
                           for t in range(n + 1)):
                        continue
                    seg = pcbnew.PCB_TRACK(b)
                    seg.SetStart(pad.GetPosition()); seg.SetEnd(v.GetPosition())
                    seg.SetWidth(MM(track_w)); seg.SetLayer(pcbnew.F_Cu if pad.IsOnLayer(pcbnew.F_Cu) else pcbnew.B_Cu)
                    seg.SetNet(net)
                    blocked = False
                    ss = seg.GetEffectiveShape(seg.GetLayer())
                    for it, _ in its:
                        if it.GetNetCode() == net.GetNetCode() or not it.IsOnLayer(seg.GetLayer()):
                            continue
                        need = max(clearance, pcbnew.ToMM(it.GetOwnClearance(seg.GetLayer())))   # HV classes: 3 mm
                        if ss.Collide(it.GetEffectiveShape(seg.GetLayer()), MM(need)):
                            blocked = True
                            break
                    if blocked:
                        continue
                b.Add(v)
                if seg is not None:
                    b.Add(seg)
                return v, seg
        return None, None

    if a.get("fanout"):
        # before routing: a locked via (+ short track) next to every SMD pad of the pour net, so
        # signal traces can never wall a ground pad off from the back-layer pour
        done = 0
        holes_near = lambda p: any(                                         # noqa: E731
            t.Type() == pcbnew.PCB_VIA_T and t.GetNetCode() == net.GetNetCode()
            and (t.GetPosition() - p.GetPosition()).EuclideanNorm() < MM(1.6) for t in b.GetTracks())
        same_fp_tht = lambda p: any(q.GetDrillSizeX() > 0 and q.GetNetCode() == net.GetNetCode()   # noqa: E731
                                    for q in p.GetParentFootprint().Pads())
        pads = [p for p in b.GetPads() if p.GetNetCode() == net.GetNetCode() and p.GetDrillSizeX() == 0]
        only = {(o["ref"], str(o["pad"])) for o in a.get("only") or []}
        if only:                              # rescue round: just these pads, a via even if one is near
            pads = [p for p in pads if (p.GetParentFootprint().GetReference(), p.GetNumber()) in only]
        for p in pads:
            if not only and (same_fp_tht(p) or holes_near(p)):
                continue                      # thermal vias / through-hole pins already reach the back
            v, s = try_via(pcbnew.ToMM(p.GetPosition().x), pcbnew.ToMM(p.GetPosition().y), pad=p,
                           rings=tuple(round(0.7 + 0.2 * i, 2) for i in range(6)))
            if v is not None:
                v.SetLocked(True)
                if s is not None:
                    s.SetLocked(True)
                done += 1
        b.Save(a["out"])
        return {"ok": True, "fanout_vias": done, "pads": len(pads)}

    if not any(z.GetZoneName() == f"pour_{net.GetNetname()}" for z in b.Zones()):
        _pour_zones(b, net, clearance, rects)
    _fill(b)
    before = b.GetConnectivity().GetUnconnectedCount(True)

    # 1) items the pour did not join (from the caller's DRC: pads by ref/number, zone islands
    #    by position): one via (+ short track for a pad) next to each
    fps = {f.GetReference(): f for f in b.GetFootprints()}
    for tgt in a.get("targets") or []:
        if tgt.get("ref"):
            fp = fps.get(tgt["ref"])
            pad = next((p for p in (fp.Pads() if fp else []) if p.GetNumber() == str(tgt["pad"])
                        and p.GetNetCode() == net.GetNetCode()), None)
            if pad is None:
                continue
            v, s = try_via(pcbnew.ToMM(pad.GetPosition().x), pcbnew.ToMM(pad.GetPosition().y), pad=pad)
        else:
            v, s = try_via(tgt["x"], tgt["y"])
        if v is not None:
            vias_added.append(v); tracks_added += s is not None

    # 1b) pour islands not joined to the main pour: build the island graph (vias and
    #     through-hole pads link a front island to a back island) and drop a via where a
    #     stranded island lies over a main-component island of the other layer
    for _ in range(3):
        _fill(b)
        isl = _islands(b, net)
        if not isl:
            break
        main = _main_component(b, net, isl)
        stranded = [i for i in range(len(isl)) if i not in main]
        if not stranded:
            break
        added = 0
        for i in stranded:
            layer, polys, k = isl[i]
            others = [(isl[j][1], isl[j][2]) for j in main if isl[j][0] != layer]
            bbx = polys.Outline(k).BBox()
            gx0, gy0, gx1, gy1 = (pcbnew.ToMM(v) for v in (bbx.GetLeft(), bbx.GetTop(), bbx.GetRight(), bbx.GetBottom()))
            cx, cy = (gx0 + gx1) / 2, (gy0 + gy1) / 2
            cands = sorted(((gx0 + ii * 0.4, gy0 + jj * 0.4) for ii in range(int((gx1 - gx0) / 0.4) + 1)
                            for jj in range(int((gy1 - gy0) / 0.4) + 1)),
                           key=lambda c: (c[0] - cx) ** 2 + (c[1] - cy) ** 2)
            done = False
            for (x, y) in cands:
                pt = pcbnew.VECTOR2I(MM(x), MM(y))
                if not polys.Contains(pt, k) or not any(op.Contains(pt, ok) for op, ok in others):
                    continue
                v, _ = try_via(x, y, rings=(0.0,))
                if v is not None:
                    island_vias += 1; added += 1; done = True
                    break
            if not done:          # too small for a via: a short track from one of its pads to a via
                for p in b.GetPads():
                    if p.GetNetCode() == net.GetNetCode() and p.IsOnLayer(layer) and polys.Contains(p.GetPosition(), k):
                        v, s = try_via(pcbnew.ToMM(p.GetPosition().x), pcbnew.ToMM(p.GetPosition().y), pad=p,
                                       where=lambda x, y: any(op.Contains(pcbnew.VECTOR2I(MM(x), MM(y)), ok)
                                                              for op, ok in others))
                        if v is not None:
                            vias_added.append(v); tracks_added += s is not None; added += 1
                            break
        if not added:
            break

    # 2) stitching: tie the two pours together every ~5 mm where there is room
    step = float(a.get("stitch", 5.0))
    y = by0 + step / 2
    stitched = 0
    while step > 0 and y < by1:
        x = bx0 + step / 2
        while x < bx1:
            v, _ = try_via(x, y) if _pour_here(b, net, x, y) else (None, None)
            stitched += v is not None
            x += step
        y += step
    # 3) edge fence (EMC): ground vias along the board edge every `fence` mm, so the two pours are
    #    tied together where fringing fields leave the board (route/emc.py EDGE_STITCH checks ≤10 mm)
    fence = float(a.get("fence", 5.0)) if step > 0 else 0.0
    fenced = 0
    if fence > 0:
        ins = edge + via_d / 2 + 0.2
        lines = [((bx0 + ins, by0 + ins), (bx1 - ins, by0 + ins)), ((bx0 + ins, by1 - ins), (bx1 - ins, by1 - ins)),
                 ((bx0 + ins, by0 + ins), (bx0 + ins, by1 - ins)), ((bx1 - ins, by0 + ins), (bx1 - ins, by1 - ins))]
        near = (0.0, 0.5, 1.0, 1.5, 2.0)
        for (x0, y0), (x1, y1) in lines:
            L = math.hypot(x1 - x0, y1 - y0)
            n = max(1, int(L // fence))
            for i in range(n + 1):
                x, y = x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * i / n
                have = any(t.Type() == pcbnew.PCB_VIA_T and t.GetNetCode() == net.GetNetCode() and
                           math.hypot(pcbnew.ToMM(t.GetPosition().x) - x, pcbnew.ToMM(t.GetPosition().y) - y) < fence / 2
                           for t in b.GetTracks())
                if have or not _pour_here(b, net, x, y):
                    continue
                v, _ = try_via(x, y, rings=near)
                fenced += v is not None
            # a blocked fence point leaves a ~2×fence gap: try more spots inside every gap over 1.6×fence
            ux, uy = (x1 - x0) / L, (y1 - y0) / L
            for _ in range(3):
                pos = sorted([0.0, L] + [
                    (pcbnew.ToMM(t.GetPosition().x) - x0) * ux + (pcbnew.ToMM(t.GetPosition().y) - y0) * uy
                    for t in b.GetTracks() if t.Type() == pcbnew.PCB_VIA_T and t.GetNetCode() == net.GetNetCode()
                    and abs((pcbnew.ToMM(t.GetPosition().x) - x0) * uy - (pcbnew.ToMM(t.GetPosition().y) - y0) * ux) <= 3.0 - ins])   # emc EDGE_BAND_MM
                gaps = [(a_, b_) for a_, b_ in zip(pos, pos[1:]) if b_ - a_ > 1.6 * fence]
                added = 0
                for a_, b_ in gaps:
                    for f in (0.5, 0.35, 0.65, 0.2, 0.8):
                        d = a_ + (b_ - a_) * f
                        x, y = x0 + ux * d, y0 + uy * d
                        if not _pour_here(b, net, x, y):
                            continue
                        v, _ = try_via(x, y, rings=near)
                        if v is not None:
                            fenced += 1; added += 1
                            break
                if not added:
                    break
    _fill(b)
    conn = b.GetConnectivity()
    after = conn.GetUnconnectedCount(True)
    b.Save(a["out"])
    return {"ok": True, "unconnected_before": before, "unconnected_after": after,
            "pad_vias": len(vias_added), "pad_tracks": tracks_added, "island_vias": island_vias,
            "stitch_vias": stitched, "fence_vias": fenced}


def stranded(a):
    """SMD pads of the net on pour islands that are not joined to the main pour."""
    b = pcbnew.LoadBoard(a["in"])
    net = b.FindNet(a.get("net", "GND"))
    out = []
    if net is not None:
        _fill(b)
        isl = _islands(b, net)
        main = _main_component(b, net, isl) if isl else set()
        for i in (i for i in range(len(isl)) if i not in main):
            layer, polys, k = isl[i]
            for p in b.GetPads():
                if p.GetNetCode() == net.GetNetCode() and p.GetDrillSizeX() == 0 and p.IsOnLayer(layer) \
                        and polys.Contains(p.GetPosition(), k):
                    out.append({"ref": p.GetParentFootprint().GetReference(), "pad": p.GetNumber(),
                                "x": pcbnew.ToMM(p.GetPosition().x), "y": pcbnew.ToMM(p.GetPosition().y)})
    return {"ok": True, "pads": out}


def _islands(b, net) -> list:
    """[(layer, filled poly set, outline index)] of every filled island of the net's pours."""
    out = []
    for z in b.Zones():
        if z.GetNetCode() != net.GetNetCode() or z.GetIsRuleArea():
            continue
        for layer in _cu(b):
            if z.IsOnLayer(layer):
                polys = z.GetFilledPolysList(layer)
                out += [(layer, polys, k) for k in range(polys.OutlineCount())]
    return out


def _main_component(b, net, isl) -> set:
    """Islands connected (through vias / through-hole pads / tracks of the net) to the
    largest island."""
    links = [t.GetPosition() for t in b.GetTracks()
             if t.Type() == pcbnew.PCB_VIA_T and t.GetNetCode() == net.GetNetCode()]
    links += [p.GetPosition() for p in b.GetPads() if p.GetNetCode() == net.GetNetCode() and p.GetDrillSizeX() > 0]
    adj = {i: set() for i in range(len(isl))}
    for pt in links:
        hit = [i for i, (_, polys, k) in enumerate(isl) if polys.Contains(pt, k)]
        for i in hit:
            adj[i] |= set(hit) - {i}
    # SMD pads + short tracks of the net join islands of the same layer they touch
    for p in b.GetPads():
        if p.GetNetCode() != net.GetNetCode() or p.GetDrillSizeX() > 0:
            continue
        hit = [i for i, (L, polys, k) in enumerate(isl) if p.IsOnLayer(L) and polys.Contains(p.GetPosition(), k)]
        for i in hit:
            adj[i] |= set(hit) - {i}
    big = max(range(len(isl)), key=lambda i: isl[i][1].Outline(isl[i][2]).Area())
    seen, stack = {big}, [big]
    while stack:
        for j in adj[stack.pop()]:
            if j not in seen:
                seen.add(j); stack.append(j)
    return seen


def _pour_here(b, net, x, y) -> bool:
    pt = pcbnew.VECTOR2I(MM(x), MM(y))
    hit = 0
    for z in b.Zones():
        if z.GetNetCode() == net.GetNetCode() and not z.GetIsRuleArea():
            for layer in (pcbnew.F_Cu, pcbnew.B_Cu):          # the outer pours (vias reach any plane)
                if z.IsOnLayer(layer) and z.GetFilledPolysList(layer).Contains(pt):
                    hit += 1
    return hit == 2


def ripup(a):
    """Remove the unlocked (force: all but the crystal stubs) copper of the given nets, and of any net within
    `radius` mm of the given points, so the next pass can route the failing connections first."""
    b = pcbnew.LoadBoard(a["in"])
    nets = set(a.get("nets") or [])
    pts = [pcbnew.VECTOR2I(MM(x), MM(y)) for x, y in a.get("points") or []]
    r = MM(float(a.get("radius", 2.5)))
    removed, touched = 0, set()
    key = lambda p, q: tuple(sorted([(round(p[0], 3), round(p[1], 3)), (round(q[0], 3), round(q[1], 3))]))  # noqa: E731
    stubs = {key(p, q) for _, _, pts, _, _, _ in crystal_stubs(b, check=False) for p, q in zip(pts, pts[1:])}
    for t in list(b.GetTracks()):
        if t.IsLocked() and not a.get("force"):
            continue
        if t.IsLocked() and t.Type() == pcbnew.PCB_TRACE_T and key(
                *[(pcbnew.ToMM(v.x), pcbnew.ToMM(v.y)) for v in (t.GetStart(), t.GetEnd())]) in stubs:
            continue                           # a crystal stub stays, even under force
        name = t.GetNetname()
        near = any(t.GetEffectiveShape(t.GetLayer() if t.Type() != pcbnew.PCB_VIA_T else pcbnew.F_Cu)
                   .Collide(pcbnew.SHAPE_CIRCLE(p, r), 0) for p in pts) if pts else False
        if name in nets or name.lstrip("/") in nets or (near and name != a.get("keep")):
            b.Remove(t)
            removed += 1
            touched.add(name)
    b.Save(a["out"])
    return {"ok": True, "removed": removed, "nets": sorted(touched)}


def widen(a):
    """Routing runs high-current nets at their neck width (the DSN class width is capped by the
    finest pad pitch they meet). Here every segment of such a net is widened to the width its
    current needs, or as far towards it as other-net copper, keep-outs and the board edge allow.
    Segments next to fine-pitch pads stay narrow: those are short necks. Reports, per net, the
    total and longest length still narrower than needed."""
    b = pcbnew.LoadBoard(a["in"])
    clearance = float(a.get("clearance", 0.2))
    edge = float(a.get("edge", 0.3))
    rects = [tuple(r) for r in (a.get("keepouts") or [])]
    bb = b.GetBoardEdgesBoundingBox()
    bx0, by0, bx1, by1 = (pcbnew.ToMM(v) for v in (bb.GetLeft(), bb.GetTop(), bb.GetRight(), bb.GetBottom()))
    others = [p for p in b.GetPads()] + [t for t in b.GetTracks()]
    report, changed = {}, 0
    straps = bool(a.get("straps", True))
    for z in list(b.Zones()):                   # a later round rebuilds its straps
        if z.GetZoneName().startswith("strap_"):
            b.Remove(z)
    pending = []                                # (net, segment, need, length) still narrow after widening
    for name, wt in sorted(a["widths"].items()):
        target, need = (wt["target"], wt["need"]) if isinstance(wt, dict) else (wt, wt)
        net = b.FindNet(name)
        if net is None:
            continue
        code = net.GetNetCode()
        segs = [t for t in b.GetTracks() if t.Type() == pcbnew.PCB_TRACE_T and t.GetNetCode() == code]
        narrow, longest, total = 0.0, 0.0, 0.0
        for s in segs:
            w0 = pcbnew.ToMM(s.GetWidth())
            length = pcbnew.ToMM(s.GetLength())
            total += length
            w = w0
            if w0 + 1e-6 < target:
                layer = s.GetLayer()
                cands = [o for o in others if o.GetNetCode() != code and o.IsOnLayer(layer)]
                w = target
                while w > w0 + 1e-6:
                    s.SetWidth(MM(w))
                    if _fits(s, layer, cands, clearance, (bx0, by0, bx1, by1), edge, rects):
                        break
                    w = round(w - 0.05, 3)
                if w <= w0 + 1e-6:
                    s.SetWidth(MM(w0))
                    w = w0
                else:
                    changed += 1
                if w + 1e-6 < need:
                    if straps and length > 0.5 and not _near_fine_pad(s, b, code, need):
                        pending.append((name, s, need, length))
                    else:
                        narrow += length
                        longest = max(longest, length)
        report[name] = {"target_mm": target, "need_mm": need, "length_mm": round(total, 2), "narrow_mm": round(narrow, 2),
                        "longest_narrow_mm": round(longest, 2)}
    # 2) copper straps: where the track could not be widened, a same-net zone along it (above the ground pour
    #    in priority) takes whatever room there is; its fill / length is the effective width
    rects = [(n, s, need, L, _strap_rect(s, STRAP_SPREAD * need)) for n, s, need, L in pending]
    zones = {}                                  # one zone per (net, layer): overlapping zones of one priority are a DRC error
    for k, (n, s, need, L, poly) in enumerate(rects):
        key = (s.GetNetCode(), s.GetLayer())
        if key not in zones:
            zones[key] = (s, pcbnew.SHAPE_POLY_SET(poly))
        else:
            zones[key][1].BooleanAdd(poly)
    prio = {code: 20 + i for i, code in enumerate(sorted({c for c, _ in zones}))}   # distinct per net
    made = {key: _strap_zone(b, s, poly, prio[key[0]]) for key, (s, poly) in zones.items()}
    if made:
        _fill(b)
        changed += len(made)
    kept = 0
    for n, s, need, L, poly in rects:
        z = made[(s.GetNetCode(), s.GetLayer())]
        got = pcbnew.SHAPE_POLY_SET(z.GetFilledPolysList(s.GetLayer())) if z.IsFilled() else None
        if got is not None:
            got.BooleanIntersection(poly)
        # the rectangle reaches STRAP_SPREAD·need/2 past each end: divide by the extended length
        eff = (got.Area() / 1e12 / (L + STRAP_SPREAD * need)) if got is not None else 0.0
        eff = max(eff, pcbnew.ToMM(s.GetWidth()))
        r = report[n]
        r["strap_zones"] = len({k for k in made if b.FindNet(n) and k[0] == b.FindNet(n).GetNetCode()})
        r["strap_min_mm"] = round(min(r.get("strap_min_mm", eff), eff), 2)
        if eff + 1e-6 < need * 0.9:
            r["narrow_mm"] = round(r["narrow_mm"] + L, 2)
            r["longest_narrow_mm"] = round(max(r["longest_narrow_mm"], L), 2)
        else:
            kept += 1
    for r in report.values():
        r.setdefault("strap_zones", 0)
    if changed:
        if any(not z.GetIsRuleArea() for z in b.Zones()):
            _fill(b)                            # a pour already on the board follows the wider copper
        b.Save(a["out"])
    return {"ok": True, "widened": changed, "straps_ok": kept, "nets": report}


STRAP_SPREAD = 2.0      # strap rectangle width / needed width: the fill can grow to whichever side has room


def _near_fine_pad(s, b, code, need, r=0.6) -> bool:
    """A segment that ends on a pad narrower than its needed width is a neck, not a strap candidate."""
    for p in b.GetPads():
        if p.GetNetCode() != code:
            continue
        w = min(pcbnew.ToMM(p.GetSize().x), pcbnew.ToMM(p.GetSize().y))
        if w >= need:                          # a pad as wide as the current needs is no neck
            continue
        for pt in (s.GetStart(), s.GetEnd()):
            if p.HitTest(pt, MM(r)) and pcbnew.ToMM(s.GetLength()) < 1.5 * w + 1.0:
                return True
    return False


def _strap_rect(s, width):
    """A rectangle `width` wide around a track segment, ends extended by width/2 (nm polygon)."""
    import math
    x0, y0, x1, y1 = s.GetStart().x, s.GetStart().y, s.GetEnd().x, s.GetEnd().y
    L = math.hypot(x1 - x0, y1 - y0) or 1.0
    ux, uy = (x1 - x0) / L, (y1 - y0) / L
    h = MM(width / 2)
    poly = pcbnew.SHAPE_POLY_SET()
    poly.NewOutline()
    for x, y in ((x0 - ux * h - uy * h, y0 - uy * h + ux * h), (x1 + ux * h - uy * h, y1 + uy * h + ux * h),
                 (x1 + ux * h + uy * h, y1 + uy * h - ux * h), (x0 - ux * h + uy * h, y0 - uy * h - ux * h)):
        poly.Append(int(x), int(y))
    return poly


def _strap_zone(b, s, poly, priority):
    """Same-net copper zone over the union of a net's strap rectangles on one layer, above the ground pour."""
    z = pcbnew.ZONE(b)
    z.SetLayer(s.GetLayer()); z.SetNet(s.GetNet())
    z.Outline().Append(poly)
    z.SetAssignedPriority(priority)
    z.SetMinThickness(MM(0.2))
    z.SetPadConnection(pcbnew.ZONE_CONNECTION_FULL)
    z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
    z.SetZoneName(f"strap_{s.GetNetname().lstrip('/')}")
    b.Add(z)
    return z


def _fits(s, layer, cands, clearance, box, edge, rects) -> bool:
    x0, y0, x1, y1 = box
    hw = pcbnew.ToMM(s.GetWidth()) / 2
    for pt in (s.GetStart(), s.GetEnd()):
        x, y = pcbnew.ToMM(pt.x), pcbnew.ToMM(pt.y)
        if not (x0 + edge + hw <= x <= x1 - edge - hw and y0 + edge + hw <= y <= y1 - edge - hw):
            return False
        if _in_rects(x, y, rects, hw + clearance):
            return False
    shape = s.GetEffectiveShape(layer)
    return not any(shape.Collide(o.GetEffectiveShape(layer),
                                 MM(max(clearance, pcbnew.ToMM(o.GetOwnClearance(layer))))) for o in cands)


def heat(a):
    """Thermal copper (M3.6): for each {ref, mm2}, a top-layer zone on the net of the part's largest
    pad (the tab of a SOT-223 regulator), square, centred on that pad, above the ground pour in
    priority so it takes that area. Only fill connected to the pad is kept (islands removed).
    Reports the filled area per part; the caller keeps the board only if routing stays clean."""
    import math
    b = pcbnew.LoadBoard(a["in"])
    fab = a.get("fab") or {}
    clearance = float(fab.get("netclasses", {}).get("Default", {}).get("clearance", 0.2))
    edge = float(fab.get("rules", {}).get("min_copper_edge_clearance", 0.3)) + 0.25
    bb = b.GetBoardEdgesBoundingBox()
    bx0, by0, bx1, by1 = (pcbnew.ToMM(v) for v in (bb.GetLeft(), bb.GetTop(), bb.GetRight(), bb.GetBottom()))
    fps = {f.GetReference(): f for f in b.GetFootprints()}
    out, zones = [], []
    for it in a.get("items", []):
        fp = fps.get(it["ref"])
        if fp is None or not list(fp.Pads()):
            out.append({"ref": it["ref"], "error": "no such footprint"})
            continue
        pad = max(fp.Pads(), key=lambda p: p.GetSizeX() * p.GetSizeY())
        net = pad.GetNet()
        side = math.sqrt(float(it["mm2"])) * 1.4        # room for the cut-outs around other copper
        px, py = pcbnew.ToMM(pad.GetPosition().x), pcbnew.ToMM(pad.GetPosition().y)
        x0, y0 = max(bx0 + edge, px - side / 2), max(by0 + edge, py - side / 2)
        x1, y1 = min(bx1 - edge, px + side / 2), min(by1 - edge, py + side / 2)
        layer = pcbnew.B_Cu if fp.IsFlipped() else pcbnew.F_Cu
        z = pcbnew.ZONE(b)
        z.SetLayer(layer); z.SetNet(net)
        _rect_outline(z.Outline(), x0, y0, x1, y1)
        z.SetLocalClearance(MM(clearance)); z.SetMinThickness(MM(0.2))
        z.SetPadConnection(pcbnew.ZONE_CONNECTION_FULL)
        z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
        z.SetAssignedPriority(10)
        z.SetZoneName(f"heat_{it['ref']}")
        b.Add(z)
        zones.append((it, z, net.GetNetname()))
    _fill(b)
    for it, z, nn in zones:
        got = z.CalculateFilledArea() / 1e12            # nm² → mm²
        out.append({"ref": it["ref"], "net": nn.lstrip("/"), "need_mm2": float(it["mm2"]), "got_mm2": round(got, 1)})
    b.Save(a["out"])
    return {"ok": True, "heat": out}


OPS = {"stranded": stranded, "heat": heat, "widen": widen, "clean": clean, "trim": trim, "loop_straps": loop_straps, "ripup": ripup, "prepare": prepare, "import": do_import, "pour": pour, "lock": lock}

if __name__ == "__main__":
    print(json.dumps(OPS[sys.argv[1]](json.loads(sys.argv[2]))), flush=True)
    import os
    os._exit(0)          # skip pcbnew teardown: it can crash on removed items after the work is saved
