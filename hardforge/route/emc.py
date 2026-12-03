"""EMC design-rule checks on a routed, poured board (M3.7, v1).

Rule-of-thumb checks that catch the layout mistakes behind most radiated-emission and ESD failures
on small 2-layer boards. They are design guidance, not a compliance test: certification needs a lab.

  RETURN_PATH   a critical signal (differential pairs, clocks, crystal, switch node) must have ground
                copper on a neighbouring layer under it (the other side; on 4 layers the plane); reports the
                share and the longest stretch without
                (not measured within PIN_MM of the net's own through-hole pads: a connector pin's antipad)
  ESD_DISTANCE  every connector pin that has an ESD/TVS part on its net must reach that part's pad
                within ESD_MM (straight line): a long stub radiates the discharge into the board
  EDGE_STITCH   ground vias along the board edge no further apart than STITCH_MM
  EDGE_SIGNAL   critical signals keep EDGE_MM from the board edge (fringing fields radiate at the edge)
  CRYSTAL       crystal nets stay short (≤ XTAL_MM of track) and no other signal runs under the crystal
                (its courtyard on the far layer, between its pads on its own layer): stray coupling pulls the frequency and radiates the clock;
                prevented at routing by track-only rule areas (pcbops.crystal_rects)
  HV_CLEARANCE  copper of a high-voltage net (relay contacts, mains terminals) keeps its clearance from all
                other copper, ground pour included (pads of one footprint excepted: the part's own spacing)

Run in a subprocess (pcbnew): `python -m hardforge.route.emc '<json args>'` → one JSON line.
Arguments: {"pcb": path, "critical": [net names], "ground": "GND", "keepouts": [[x0,y0,x1,y1], ...],
            "hv": {net: clearance_mm}}.
"""
from __future__ import annotations

import json
import math
import re
import sys

ESD_MM = 10.0
STITCH_MM = 10.0
EDGE_MM = 1.0
EDGE_BAND_MM = 3.0
XTAL_MM = 15.0
PIN_MM = 0.6            # around a net's own through-hole pad (antipad) RETURN_PATH is not measured
GAP_MM = 1.0            # a stretch without reference plane longer than this fails RETURN_PATH
PROTECTION = re.compile(r"USBLC6|NUP2105|SMAJ|SMBJ|SMCJ|PESD|TPD\d|ESD|PRTR5V|SP05|TVS", re.I)


def _mm(v):
    import pcbnew
    return pcbnew.ToMM(v)


def run(a: dict) -> dict:
    import pcbnew
    b = pcbnew.LoadBoard(a["pcb"])
    pcbnew.ZONE_FILLER(b).Fill(b.Zones())
    gnd = b.FindNet(a.get("ground", "GND"))
    gcode = gnd.GetNetCode() if gnd else -1
    # compiler names ("buck/SW") and board names ("/buck_SW") differ: accept both spellings
    crit = {v for n in a.get("critical", []) for v in (n.lstrip("/"), n.lstrip("/").replace("/", "_"))}
    bb = b.GetBoardEdgesBoundingBox()
    X0, Y0, X1, Y1 = (_mm(v) for v in (bb.GetLeft(), bb.GetTop(), bb.GetRight(), bb.GetBottom()))
    keep = [tuple(r) for r in a.get("keepouts") or []]
    gzones = [z for z in b.Zones() if z.GetNetCode() == gcode and not z.GetIsRuleArea()]
    checks = []

    stack = list(b.GetEnabledLayers().CuStack())

    def ground_under(x, y, layer) -> bool:
        """Ground copper on a neighbouring layer of the stack (2 layers: the other side; 4: the plane)."""
        i = stack.index(layer) if layer in stack else 0
        near = [stack[j] for j in (i - 1, i + 1) if 0 <= j < len(stack)]
        pt = pcbnew.VECTOR2I(pcbnew.FromMM(x), pcbnew.FromMM(y))
        return any(z.IsOnLayer(o) and z.GetFilledPolysList(o).Contains(pt) for z in gzones for o in near)

    # RETURN_PATH
    done = set()
    for net in sorted(crit):
        n = b.FindNet("/" + net) or b.FindNet(net)
        if n is None or n.GetNetCode() in done:
            continue
        done.add(n.GetNetCode())
        net = n.GetNetname().lstrip("/")
        total = bare = longest = run_ = 0.0
        # the track entering its own through-hole pad (a connector pin) crosses the pad's antipad:
        # no plane is possible there, so those samples are not counted
        own_th = [p for p in b.GetPads() if p.GetNetCode() == n.GetNetCode() and p.GetDrillSizeX() > 0]

        def at_own_pin(x, y) -> bool:
            pt = pcbnew.VECTOR2I(pcbnew.FromMM(x), pcbnew.FromMM(y))
            return any(p.HitTest(pt, pcbnew.FromMM(PIN_MM)) for p in own_th)
        for t in b.GetTracks():
            if t.Type() != pcbnew.PCB_TRACE_T or t.GetNetCode() != n.GetNetCode():
                continue
            s, e, L = t.GetStart(), t.GetEnd(), _mm(t.GetLength())
            k = max(1, int(L / 0.25))
            for i in range(k):
                f = (i + 0.5) / k
                x, y = _mm(s.x) + f * (_mm(e.x) - _mm(s.x)), _mm(s.y) + f * (_mm(e.y) - _mm(s.y))
                if own_th and at_own_pin(x, y):
                    continue
                total += L / k
                if ground_under(x, y, t.GetLayer()):
                    run_ = 0.0
                else:
                    bare += L / k
                    run_ += L / k
                    longest = max(longest, run_)
            run_ = 0.0
        if total:
            checks.append({"code": "RETURN_PATH", "net": net, "ok": longest <= GAP_MM,
                           "length_mm": round(total, 1), "no_plane_mm": round(bare, 1),
                           "longest_gap_mm": round(longest, 2)})

    # ESD_DISTANCE
    fps = list(b.GetFootprints())
    prot = [f for f in fps if PROTECTION.search(f.GetValue() + " " + (f.GetFieldText("MPN") if (getattr(f, "HasField", None) or f.HasFieldByName)("MPN") else ""))]
    prot_pads = {}
    for f in prot:
        for p in f.Pads():
            if p.GetNetCode() > 0 and p.GetNetCode() != gcode:
                prot_pads.setdefault(p.GetNetCode(), []).append((f.GetReference(), p.GetPosition()))
    for f in fps:
        if not re.match(r"(J|P|CN|X)\d", f.GetReference()):      # connectors (not JP solder jumpers)
            continue
        for p in f.Pads():
            cands = prot_pads.get(p.GetNetCode())
            if not cands:
                continue
            ref, pos = min(cands, key=lambda c: (c[1] - p.GetPosition()).EuclideanNorm())
            d = _mm(int((pos - p.GetPosition()).EuclideanNorm()))
            checks.append({"code": "ESD_DISTANCE", "pin": f"{f.GetReference()}.{p.GetNumber()}",
                           "net": p.GetNetname().lstrip("/"), "protector": ref, "distance_mm": round(d, 1),
                           "ok": d <= ESD_MM})

    # EDGE_STITCH: walk the four edges, gaps between ground vias / through-hole ground pads in the band
    holes = [(_mm(t.GetPosition().x), _mm(t.GetPosition().y)) for t in b.GetTracks()
             if t.Type() == pcbnew.PCB_VIA_T and t.GetNetCode() == gcode]
    holes += [(_mm(p.GetPosition().x), _mm(p.GetPosition().y)) for p in b.GetPads()
              if p.GetNetCode() == gcode and p.GetDrillSizeX() > 0]

    def kept_out(x, y):
        return any(r[0] - 1 <= x <= r[2] + 1 and r[1] - 1 <= y <= r[3] + 1 for r in keep)

    worst = []
    for side, (lo, hi, pick, band) in {
            "top": (X0, X1, lambda h: h[0], lambda h: h[1] - Y0 <= EDGE_BAND_MM),
            "bottom": (X0, X1, lambda h: h[0], lambda h: Y1 - h[1] <= EDGE_BAND_MM),
            "left": (Y0, Y1, lambda h: h[1], lambda h: h[0] - X0 <= EDGE_BAND_MM),
            "right": (Y0, Y1, lambda h: h[1], lambda h: X1 - h[0] <= EDGE_BAND_MM)}.items():
        pos = sorted(pick(h) for h in holes if band(h))
        # a keep-out on this edge (antenna) ends a stretch: no via belongs inside it, the stretches beside it count
        along = []
        for r in keep:
            near = {"top": r[1] - Y0 <= EDGE_BAND_MM, "bottom": Y1 - r[3] <= EDGE_BAND_MM,
                    "left": r[0] - X0 <= EDGE_BAND_MM, "right": X1 - r[2] <= EDGE_BAND_MM}[side]
            if near:
                along += [r[0], r[2]] if side in ("top", "bottom") else [r[1], r[3]]
        stops = sorted([lo] + pos + [min(max(v, lo), hi) for v in along] + [hi])
        gaps = []
        for u, v in zip(stops, stops[1:]):
            mid = (u + v) / 2
            pt = (mid, Y0 + 1) if side == "top" else (mid, Y1 - 1) if side == "bottom" else \
                 (X0 + 1, mid) if side == "left" else (X1 - 1, mid)
            if v - u > STITCH_MM and not kept_out(*pt):
                gaps.append(round(v - u, 1))
        worst.append({"side": side, "vias": len(pos), "gaps_over_mm": gaps})
    checks.append({"code": "EDGE_STITCH", "ok": not any(w["gaps_over_mm"] for w in worst), "sides": worst,
                   "limit_mm": STITCH_MM})

    # EDGE_SIGNAL
    for t in b.GetTracks():
        if t.Type() != pcbnew.PCB_TRACE_T:
            continue
        net = t.GetNetname().lstrip("/")
        if net not in crit:
            continue
        for pt in (t.GetStart(), t.GetEnd()):
            x, y = _mm(pt.x), _mm(pt.y)
            d = min(x - X0, X1 - x, y - Y0, Y1 - y)
            if d < EDGE_MM:
                checks.append({"code": "EDGE_SIGNAL", "net": net, "ok": False, "edge_mm": round(d, 2),
                               "at": [round(x, 1), round(y, 1)]})
                break
    # CRYSTAL: "under" = the courtyard on the far layer, the gaps between the pads on the crystal's own layer
    from hardforge.route.pcbops import crystal_rects
    for f in fps:
        if not re.search(r"Crystal|XTAL|Resonator", f.GetFPID().GetLibItemName().wx_str(), re.I):
            continue
        nets = {p.GetNetCode() for p in f.Pads() if p.GetNetCode() > 0 and p.GetNetCode() != gcode}
        length = sum(_mm(t.GetLength()) for t in b.GetTracks()
                     if t.Type() == pcbnew.PCB_TRACE_T and t.GetNetCode() in nets)
        areas = [(layer, pcbnew.SHAPE_RECT(pcbnew.VECTOR2I(pcbnew.FromMM(x0), pcbnew.FromMM(y0)),
                                           pcbnew.FromMM(x1 - x0), pcbnew.FromMM(y1 - y0)))
                 for layer, x0, y0, x1, y1 in crystal_rects(b, only=f.GetReference(), clearance=0.0)]
        under = sorted({t.GetNetname().lstrip("/") for t in b.GetTracks()
                        if t.Type() == pcbnew.PCB_TRACE_T and t.GetNetCode() not in nets | {gcode}
                        and any(t.GetLayer() == layer and t.GetEffectiveShape(layer).Collide(r, 0)
                                for layer, r in areas)})
        checks.append({"code": "CRYSTAL", "part": f.GetReference(), "track_mm": round(length, 1),
                       "limit_mm": XTAL_MM, "signals_under": under, "ok": length <= XTAL_MM and not under})

    # HV_CLEARANCE
    for name, clr in sorted((a.get("hv") or {}).items()):
        n = b.FindNet(name) or b.FindNet("/" + name.lstrip("/"))
        if n is None:
            continue
        code = n.GetNetCode()
        mine = [p for p in b.GetPads() if p.GetNetCode() == code] + \
               [t for t in b.GetTracks() if t.GetNetCode() == code]
        others = [p for p in b.GetPads() if p.GetNetCode() != code] + \
                 [t for t in b.GetTracks() if t.GetNetCode() != code]
        zones = [z for z in b.Zones() if z.GetNetCode() != code and not z.GetIsRuleArea()]
        bad = []
        for it in mine:
            fp = it.GetParentFootprint() if it.Type() == pcbnew.PCB_PAD_T else None
            for layer in stack:
                if not it.IsOnLayer(layer):
                    continue
                sh = it.GetEffectiveShape(layer)
                for o in others:
                    if not o.IsOnLayer(layer):
                        continue
                    if fp is not None and o.Type() == pcbnew.PCB_PAD_T and o.GetParentFootprint() == fp:
                        continue
                    if sh.Collide(o.GetEffectiveShape(layer), pcbnew.FromMM(clr - 0.01)):
                        who = (f"{o.GetParentFootprint().GetReference()}.{o.GetNumber()}"
                               if o.Type() == pcbnew.PCB_PAD_T else f"track {o.GetNetname().lstrip('/')}")
                        bad.append(who)
                for z in zones:
                    if z.IsOnLayer(layer) and sh.Collide(z.GetEffectiveShape(layer), pcbnew.FromMM(clr - 0.01)):
                        bad.append(f"zone {z.GetNetname().lstrip('/')}")
        bad = sorted(set(bad))
        checks.append({"code": "HV_CLEARANCE", "net": n.GetNetname().lstrip("/"), "clearance_mm": clr,
                       "ok": not bad, "too_close": bad[:6]})
    passed = sum(c["ok"] for c in checks)
    return {"checks": checks, "passed": passed, "total": len(checks)}


def check(pcb, critical: list[str], ground: str = "GND", keepouts=None, hv: dict | None = None) -> dict:
    """Run the checks in a subprocess (pcbnew)."""
    import os
    import subprocess
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    env = dict(os.environ, PYTHONPATH=str(root) + os.pathsep + os.environ.get("PYTHONPATH", ""))
    args = {"pcb": str(pcb), "critical": critical, "ground": ground, "keepouts": keepouts or [], "hv": hv or {}}
    r = subprocess.run([sys.executable, "-m", "hardforge.route.emc", json.dumps(args)],
                       capture_output=True, text=True, env=env, timeout=600)
    line = next((ln for ln in reversed(r.stdout.splitlines()) if ln.startswith("{")), None)
    if r.returncode or line is None:
        return {"error": (r.stderr or r.stdout)[-500:], "checks": [], "passed": 0, "total": 0}
    return json.loads(line)


def critical_nets(sp: dict, compiled) -> list[str]:
    """Nets whose return path matters: differential pairs, crystal / clock nets, switch nodes."""
    out = {n for r in sp.get("rules", []) if r.get("type") == "diff_pair" for n in r.get("nets", [])}
    out |= {r.get("net") for r in sp.get("rules", []) if r.get("type") == "noisy" and r.get("net")}
    for n, net in compiled.board.nets.items():
        if re.search(r"(^|[/_])(SW|XIN|XOUT|OSC|CLK|SCK|SCLK|XTAL)\b", n, re.I):
            out.add(n)
        elif not re.search(r"GND", n, re.I) and any(          # whatever the net is called: crystal pins
                re.search(r"Crystal|XTAL|Resonator", compiled.parts[p.ref].footprint, re.I)
                for p in net.nodes if p.ref in compiled.parts):
            out.add(n)
    return sorted(x.lstrip("/") for x in out if x)


if __name__ == "__main__":
    print(json.dumps(run(json.loads(sys.argv[1]))), flush=True)
    import os
    os._exit(0)
