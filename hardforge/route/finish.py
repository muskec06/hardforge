"""Finish routing: route the few connections Freerouting leaves open (nearly always at the MCU escape) with a
grid A* over the signal layers and through vias, against the routed board's copper.

Measured before this step (41 routed boards): every remaining open connection touches the MCU and no placement
or Freerouting setting (passes, rounds, board size, rotation, escape rule) closed them. The finished board's
free inner layer (In2 on 4 layers) usually has room for one more track.

Each connection is added on its own, ground pours are refilled and KiCad DRC decides: kept only when the open
count drops and no DRC error is added. The grid is coarse (PITCH) and obstacles are grown by clearance + half
the track width + a margin, so a kept track is DRC-clean by KiCad's own check, not by this module's geometry.

pcbnew side (subprocess):  python -m hardforge.route.finish '{"in", "out", "a", "b", ...}'
"""
from __future__ import annotations

import heapq
import json
import math
import sys

PITCH = 0.05         # mm grid (0.1 loses the ~0.14 mm free lane between tracks at a 0.5 mm pitch)
MARGIN = 0.01        # mm on top of clearance + half width
VIA_COST = 25.0      # in grid steps
RIP_MM = (1.0, 2.0)  # local rip-up radii around a boxed-in end
WINDOW = 8.0         # mm around the two ends that the search may use


def _route_one(a: dict) -> dict:
    import numpy as np
    import pcbnew
    from PIL import Image, ImageDraw

    b = pcbnew.LoadBoard(a["in"])
    mm, MM = pcbnew.ToMM, pcbnew.FromMM
    width, clr = float(a.get("width", 0.2)), float(a.get("clearance", 0.2))
    via_d, via_drill = float(a.get("via", 0.6)), float(a.get("drill", 0.3))
    edge_clr = float(a.get("edge", 0.3))
    ia, ib = (b.GetItem(pcbnew.KIID(u)).Cast() for u in (a["a"], a["b"]))
    net = ia.GetNetCode()
    if net <= 0 or ib.GetNetCode() != net:
        return {"ok": False, "why": "items not on one net"}
    ripped = set()
    if a.get("rip_mm"):                        # local rip-up: other nets' copper next to the two ends goes
        r = MM(float(a["rip_mm"]))
        from hardforge.route.pcbops import XTAL_FP
        keep = {p.GetNetCode() for f in b.GetFootprints()             # crystal nets are never ripped
                if XTAL_FP.search(f.GetFPID().GetLibItemName().wx_str()) for p in f.Pads()}
        for t in list(b.GetTracks()):
            if t.GetNetCode() == net or t.GetNetCode() in keep:
                continue
            sh = t.GetEffectiveShape(t.GetLayer() if t.Type() != pcbnew.PCB_VIA_T else pcbnew.F_Cu)
            if any(sh.Collide(pcbnew.SHAPE_CIRCLE(e.GetPosition(), r), 0) for e in (ia, ib)
                   if e.Type() == pcbnew.PCB_PAD_T):
                ripped.add(t.GetNetname())
                b.Delete(t)
    stack = list(b.GetEnabledLayers().CuStack())
    layers = [lay for lay in stack if b.GetLayerType(lay) != pcbnew.LT_POWER]
    li = {lay: k for k, lay in enumerate(layers)}

    # search window: the two ends ± WINDOW, clipped to the board
    eb = b.GetBoardEdgesBoundingBox()
    bx0, by0, bx1, by1 = (mm(v) for v in (eb.GetLeft(), eb.GetTop(), eb.GetRight(), eb.GetBottom()))
    pa, pb = ia.GetPosition(), ib.GetPosition()
    x0 = max(bx0, min(mm(pa.x), mm(pb.x)) - WINDOW)
    y0 = max(by0, min(mm(pa.y), mm(pb.y)) - WINDOW)
    x1 = min(bx1, max(mm(pa.x), mm(pb.x)) + WINDOW)
    y1 = min(by1, max(mm(pa.y), mm(pb.y)) + WINDOW)
    nx, ny = int((x1 - x0) / PITCH) + 1, int((y1 - y0) / PITCH) + 1

    def img():
        return Image.new("1", (nx, ny), 0)

    def px(v):                                 # board units → pixel coords
        return ((mm(v.x) - x0) / PITCH, (mm(v.y) - y0) / PITCH)

    def draw_poly(dr, ps):
        for k in range(ps.OutlineCount()):
            o = ps.Outline(k)
            pts = [px(o.CPoint(j)) for j in range(o.PointCount())]
            if len(pts) >= 3:
                dr.polygon(pts, fill=1)

    def grown(item, layer, by):
        ps = pcbnew.SHAPE_POLY_SET()
        item.TransformShapeToPolygon(ps, layer, MM(by), MM(0.005), pcbnew.ERROR_OUTSIDE)
        return ps

    def circle(dr, pos, r):
        cx, cy = px(pos)
        rr = r / PITCH
        dr.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), fill=1)

    trk_grow = clr + width / 2 + MARGIN
    via_grow = clr + via_d / 2 + MARGIN
    hole_grow = max(clr, float(a.get("hole_to_hole", 0.5)) - via_drill / 2) + via_drill / 2 + MARGIN
    t_imgs = {lay: img() for lay in layers}    # blocked for a track centre
    v_img = img()                              # blocked for a via centre
    t_dr = {lay: ImageDraw.Draw(im) for lay, im in t_imgs.items()}
    v_dr = ImageDraw.Draw(v_img)
    pads = [p for f in b.GetFootprints() for p in f.Pads()]
    items = pads + [t for t in b.GetTracks()]
    for it in items:
        mine = it.GetNetCode() == net and net > 0
        if not mine:
            for lay in stack:
                if not it.IsOnLayer(lay):
                    continue
                if lay in t_dr:
                    draw_poly(t_dr[lay], grown(it, lay, trk_grow))
                draw_poly(v_dr, grown(it, lay, via_grow))
        drill = 0.0
        if it.Type() == pcbnew.PCB_PAD_T and it.HasHole():
            drill = mm(max(it.GetDrillSize().x, it.GetDrillSize().y))
        elif it.Type() == pcbnew.PCB_VIA_T:
            drill = mm(it.GetDrillValue())
        if drill > 0:                          # hole to hole, also for holes of our own net
            circle(v_dr, it.GetPosition(), drill / 2 + hole_grow)
            if not mine:
                for lay in layers:
                    circle(t_dr[lay], it.GetPosition(), drill / 2 + clr + width / 2 + MARGIN)
    for z in b.Zones():                        # rule areas only: copper fills are refilled afterwards
        if not z.GetIsRuleArea():
            continue
        for lay in stack:
            if not z.IsOnLayer(lay):
                continue
            ps = z.Outline()
            if z.GetDoNotAllowTracks() and lay in t_dr:
                draw_poly(t_dr[lay], ps)
            if z.GetDoNotAllowVias():
                draw_poly(v_dr, ps)
    band = edge_clr + width / 2 + MARGIN
    vband = edge_clr + via_d / 2 + MARGIN
    for im, w in [(t_imgs[lay], band) for lay in layers] + [(v_img, vband)]:
        dr = ImageDraw.Draw(im)
        for (ex0, ey0, ex1, ey1) in ((bx0, by0, bx1, by0 + w), (bx0, by1 - w, bx1, by1),
                                     (bx0, by0, bx0 + w, by1), (bx1 - w, by0, bx1, by1)):
            dr.rectangle(((ex0 - x0) / PITCH, (ey0 - y0) / PITCH, (ex1 - x0) / PITCH, (ey1 - y0) / PITCH), fill=1)
    # the net's own pad copper is free for its tracks (fine-pitch pins: the neighbours' grown outline covers
    # the whole pad); a track that leaves the pad too close to a neighbour is caught by DRC
    own = {lay: img() for lay in layers}
    for p in pads:
        if p.GetNetCode() == net:
            for lay in layers:
                if p.IsOnLayer(lay):
                    draw_poly(ImageDraw.Draw(own[lay]), grown(p, lay, 0.0))
    blocked = np.stack([np.array(t_imgs[lay], dtype=bool) & ~np.array(own[lay], dtype=bool)
                        for lay in layers])                                        # [L, ny, nx]
    vblock = np.array(v_img, dtype=bool)

    def cells_of(item):
        """Free grid cells inside the item's copper, per routable layer."""
        out = set()
        for lay in layers:
            if not item.IsOnLayer(lay):
                continue
            im = img()
            draw_poly(ImageDraw.Draw(im), grown(item, lay, 0.0))
            ys, xs = np.nonzero(np.array(im, dtype=bool) & ~blocked[li[lay]])
            out |= {(int(x), int(y), li[lay]) for x, y in zip(xs, ys)}
        return out

    src, dst = cells_of(ia), cells_of(ib)
    if not src or not dst:
        return {"ok": False, "why": "an end has no free grid cell"}
    tx = [c[0] for c in dst]
    ty = [c[1] for c in dst]
    tbox = (min(tx), min(ty), max(tx), max(ty))

    def h(x, y):
        dx = max(tbox[0] - x, 0, x - tbox[2])
        dy = max(tbox[1] - y, 0, y - tbox[3])
        return max(dx, dy) + (math.sqrt(2) - 1) * min(dx, dy)

    L = len(layers)
    INF = float("inf")
    g = np.full((L, ny, nx), INF)
    par = {}
    pq = []
    for c in src:
        g[c[2], c[1], c[0]] = 0.0
        heapq.heappush(pq, (h(c[0], c[1]), 0.0, c))
    moves = [(1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0),
             (1, 1, math.sqrt(2)), (1, -1, math.sqrt(2)), (-1, 1, math.sqrt(2)), (-1, -1, math.sqrt(2))]
    end = None
    expanded = 0
    while pq:
        f, gc, c = heapq.heappop(pq)
        x, y, lz = c
        if gc > g[lz, y, x]:
            continue
        if c in dst:
            end = c
            break
        expanded += 1
        if expanded > 3_000_000:
            break
        for dx, dy, cost in moves:
            X, Y = x + dx, y + dy
            if not (0 <= X < nx and 0 <= Y < ny) or blocked[lz, Y, X]:
                continue
            if dx and dy and (blocked[lz, y, X] or blocked[lz, Y, x]):     # no corner cutting
                continue
            ng = gc + cost
            if ng < g[lz, Y, X]:
                g[lz, Y, X] = ng
                par[(X, Y, lz)] = c
                heapq.heappush(pq, (ng + h(X, Y), ng, (X, Y, lz)))
        if not vblock[y, x]:
            for lo in range(L):
                if lo == lz or blocked[lo, y, x]:
                    continue
                ng = gc + VIA_COST
                if ng < g[lo, y, x]:
                    g[lo, y, x] = ng
                    par[(x, y, lo)] = c
                    heapq.heappush(pq, (ng + h(x, y), ng, (x, y, lo)))
    if end is None:
        return {"ok": False, "why": "no path", "expanded": expanded}
    path = [end]
    while path[-1] in par:
        path.append(par[path[-1]])
    path.reverse()

    def xy(c):
        return pcbnew.VECTOR2I(MM(x0 + c[0] * PITCH), MM(y0 + c[1] * PITCH))

    n_tr = n_via = 0
    length = 0.0
    k = 0
    while k < len(path) - 1:
        c = path[k]
        if path[k + 1][2] != c[2]:             # layer change: a through via here
            v = pcbnew.PCB_VIA(b)
            v.SetPosition(xy(c))
            v.SetWidth(MM(via_d))
            v.SetDrill(MM(via_drill))
            v.SetNetCode(net)
            b.Add(v)
            n_via += 1
            k += 1
            continue
        d = (path[k + 1][0] - c[0], path[k + 1][1] - c[1])
        j = k + 1
        while j + 1 < len(path) and path[j + 1][2] == c[2] and \
                (path[j + 1][0] - path[j][0], path[j + 1][1] - path[j][1]) == d:
            j += 1
        t = pcbnew.PCB_TRACK(b)
        t.SetStart(xy(c))
        t.SetEnd(xy(path[j]))
        t.SetWidth(MM(width))
        t.SetLayer(layers[c[2]])
        t.SetNetCode(net)
        b.Add(t)
        n_tr += 1
        length += math.dist((c[0], c[1]), (path[j][0], path[j][1])) * PITCH
        k = j
    pcbnew.ZONE_FILLER(b).Fill(b.Zones())
    b.Save(a["out"])
    return {"ok": True, "tracks": n_tr, "vias": n_via, "length_mm": round(length, 2), "expanded": expanded,
            "ripped": sorted(ripped)}


def finish(pcb_in, pcb_out, fab: dict | None = None, pour_net: str = "GND", max_conn: int = 6) -> dict:
    """Route the open connections of a routed board one by one; each kept only if KiCad DRC agrees (fewer
    open connections, no new error). Writes pcb_out (a copy of pcb_in when nothing was kept)."""
    import os
    import shutil
    import subprocess
    from pathlib import Path

    from hardforge.route import freeroute as F
    fab = fab or {}
    nc = (fab.get("netclasses") or {}).get("Default", {})
    rules = fab.get("rules") or {}
    base = {"width": float(nc.get("track_width", 0.2)), "clearance": float(nc.get("clearance", 0.2)),
            "via": float(nc.get("via_diameter", 0.6)), "drill": float(nc.get("via_drill", 0.3)),
            "edge": float(rules.get("min_copper_edge_clearance", 0.3)),
            "hole_to_hole": float(rules.get("min_hole_to_hole", 0.5))}
    pcb_in, pcb_out = Path(pcb_in), Path(pcb_out)
    work = pcb_out.parent / "finish_work"
    work.mkdir(parents=True, exist_ok=True)
    cur = work / "cur.kicad_pcb"
    shutil.copy(pcb_in, cur)
    if pcb_in.with_suffix(".kicad_pro").exists():
        F._copy_pro(pcb_in.with_suffix(".kicad_pro"), cur)

    def state(p):
        d = F._drc(p)
        errs = sum(1 for v in d["violations"] if v["severity"] == "error")
        return d, errs, d.get("unconnected_items", [])

    root = Path(__file__).resolve().parents[2]
    env = dict(os.environ, PYTHONPATH=str(root) + os.pathsep + os.environ.get("PYTHONPATH", ""))
    pro = pcb_in.with_suffix(".kicad_pro")

    def one(src, out, pair, rip=0.0):
        r = subprocess.run([sys.executable, "-m", "hardforge.route.finish",
                            json.dumps({**base, "in": str(src), "out": str(out), "a": pair[0], "b": pair[1],
                                        **({"rip_mm": rip} if rip else {})})],
                           capture_output=True, text=True, env=env, timeout=900)
        line = next((ln for ln in reversed(r.stdout.splitlines()) if ln.startswith("{")), None)
        res = json.loads(line) if line else {"ok": False, "why": (r.stderr or "")[-300:]}
        if res.get("ok") and pro.exists():
            F._copy_pro(pro, out)
        return res

    def repair(board, before):
        """After a rip-up: route the connections that are open now but were not before (the ripped nets)."""
        old = {(x["items"][0]["uuid"], x["items"][1]["uuid"]) for x in before if len(x["items"]) >= 2}
        done, failed = 0, set()
        for _ in range(16):
            _, _, now = state(board)
            new = [(x["items"][0]["uuid"], x["items"][1]["uuid"]) for x in now if len(x["items"]) >= 2]
            new = [q for q in new if q not in old and q not in failed]
            if not new:
                break
            tmp = board.with_name(board.stem + "_r.kicad_pcb")
            if one(board, tmp, new[0]).get("ok"):
                shutil.copy(tmp, board)
                done += 1
            else:
                failed.add(new[0])
        return done

    d, errs, opens = state(cur)
    start_open, tried, kept = len(opens), [], []
    for _ in range(max_conn):
        cand = [u for u in opens if len(u["items"]) >= 2 and
                (u["items"][0]["uuid"], u["items"][1]["uuid"]) not in {t["pair"] for t in tried}]
        if not cand:
            break
        u = cand[0]
        pair = (u["items"][0]["uuid"], u["items"][1]["uuid"])
        trial = work / f"t{len(tried)}.kicad_pcb"
        rec = {"pair": pair, "net": u["items"][0]["description"].split("[")[-1].split("]")[0]}
        res = one(cur, trial, pair)
        if not res.get("ok"):                  # boxed in: rip the neighbours, route this first, then them
            for rip in RIP_MM:
                res = one(cur, trial, pair, rip)
                if res.get("ok"):
                    res["repaired"] = repair(trial, opens)
                    break
        rec.update(res)
        if res.get("ok"):
            d2, e2, o2 = state(trial)
            rec.update({"errors_after": e2, "open_after": len(o2)})
            if e2 <= errs and len(o2) < len(opens):
                shutil.copy(trial, cur)
                errs, opens = e2, o2
                rec["kept"] = True
                kept.append(rec)
        tried.append(rec)
    shutil.copy(cur, pcb_out)
    return {"open_before": start_open, "open_after": len(opens), "errors": errs,
            "kept": len(kept), "tried": [{k: v for k, v in t.items() if k != "pair"} for t in tried]}


if __name__ == "__main__":
    print(json.dumps(_route_one(json.loads(sys.argv[1]))), flush=True)
