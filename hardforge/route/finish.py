"""Finish routing: route the few connections Freerouting leaves open (nearly always at the MCU escape) with a
grid A* over the signal layers and through vias, against the routed board's copper.

Measured before this step (41 routed boards): every remaining open connection touches the MCU and no placement
or Freerouting setting (passes, rounds, board size, rotation, escape rule) closed them.

Two modes, both on a PITCH grid with obstacles grown by clearance + half the track width + MARGIN:
  single     one open connection, everything else fixed.
  negotiate  the open connection's end is boxed in by neighbouring tracks: rip the other nets' copper within
             rip_mm of its pads, then route every connection that is open now (ours + the ripped nets') together,
             PathFinder style: each round every connection is re-routed with a cost for cells near other nets'
             paths, rising each round, plus a history cost where they kept colliding; done when none collide.
Every result goes back to the caller, who keeps it only when KiCad DRC agrees (fewer open connections, no new
error) — the grid is an approximation, KiCad's check is the judge.

pcbnew side (subprocess):  python -m hardforge.route.finish '{"mode", "in", "out", "a", "b", ...}'
"""
from __future__ import annotations

import heapq
import json
import math
import sys

PITCH = 0.05         # mm grid (0.1 loses the ~0.14 mm free lane between tracks at a 0.5 mm pitch)
MARGIN = 0.01        # mm on top of clearance + half width
VIA_COST = 25.0      # in grid steps
RIP_MM = (1.5, 2.5, 3.5) # local rip-up radii around a boxed-in end
AVOID_COST = 10.0    # times the step cost: under a critical net (its ground return would be cut)
AVOID_MM = 0.5       # around that copper
WINDOW = 8.0         # mm around the ends that a search may use
NEGOTIATE_ROUNDS = 30


class _Grid:
    """Rasterised copper of a board window: per routable layer, where a track centre may go, and where a via
    centre may go, with chosen nets left out (they are being routed)."""

    def __init__(self, b, a: dict, box):
        import pcbnew
        self.b, self.pcbnew = b, pcbnew
        self.mm, self.MM = pcbnew.ToMM, pcbnew.FromMM
        self.width, self.clr = float(a.get("width", 0.2)), float(a.get("clearance", 0.2))
        self.via_d, self.via_drill = float(a.get("via", 0.6)), float(a.get("drill", 0.3))
        self.edge_clr = float(a.get("edge", 0.3))
        self.h2h = float(a.get("hole_to_hole", 0.5))
        self.stack = list(b.GetEnabledLayers().CuStack())
        self.layers = [lay for lay in self.stack if b.GetLayerType(lay) != pcbnew.LT_POWER]
        self.li = {lay: k for k, lay in enumerate(self.layers)}
        eb = b.GetBoardEdgesBoundingBox()
        self.board = tuple(self.mm(v) for v in (eb.GetLeft(), eb.GetTop(), eb.GetRight(), eb.GetBottom()))
        bx0, by0, bx1, by1 = self.board
        self.x0, self.y0 = max(bx0, box[0] - WINDOW), max(by0, box[1] - WINDOW)
        x1, y1 = min(bx1, box[2] + WINDOW), min(by1, box[3] + WINDOW)
        self.nx, self.ny = int((x1 - self.x0) / PITCH) + 1, int((y1 - self.y0) / PITCH) + 1
        self.pads = [p for f in b.GetFootprints() for p in f.Pads()]

    # ---- raster helpers
    def img(self):
        from PIL import Image
        return Image.new("1", (self.nx, self.ny), 0)

    def px(self, v):
        return ((self.mm(v.x) - self.x0) / PITCH, (self.mm(v.y) - self.y0) / PITCH)

    def draw_poly(self, dr, ps):
        for k in range(ps.OutlineCount()):
            o = ps.Outline(k)
            pts = [self.px(o.CPoint(j)) for j in range(o.PointCount())]
            if len(pts) >= 3:
                dr.polygon(pts, fill=1)

    def grown(self, item, layer, by):
        ps = self.pcbnew.SHAPE_POLY_SET()
        item.TransformShapeToPolygon(ps, layer, self.MM(by), self.MM(0.005), self.pcbnew.ERROR_OUTSIDE)
        return ps

    def circle(self, dr, pos, r):
        cx, cy = self.px(pos)
        rr = r / PITCH
        dr.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), fill=1)

    # ---- obstacles
    def obstacles(self, free_nets: set, owner: dict | None = None):
        """Blocked masks with the copper of `free_nets` left out. owner: {net: (track imgs, via img)} receives
        that net's own (fixed, not ripped) copper drawn as an obstacle for the other free nets."""
        import numpy as np
        from PIL import ImageDraw
        pcbnew = self.pcbnew
        w, clr = self.width, self.clr
        trk_grow, via_grow = clr + w / 2 + MARGIN, clr + self.via_d / 2 + MARGIN
        hole_grow = max(clr, self.h2h - self.via_drill / 2) + self.via_drill / 2 + MARGIN
        t_imgs = {lay: self.img() for lay in self.layers}
        v_img = self.img()
        dr_t = {lay: ImageDraw.Draw(im) for lay, im in t_imgs.items()}
        dr_v = ImageDraw.Draw(v_img)
        for it in self.pads + list(self.b.GetTracks()):
            n = it.GetNetCode()
            mine = n in free_nets and n > 0
            if mine and owner is not None and n in owner:
                tgt_t = {lay: ImageDraw.Draw(im) for lay, im in owner[n][0].items()}
                tgt_v = ImageDraw.Draw(owner[n][1])
            elif mine:
                tgt_t, tgt_v = None, None
            else:
                tgt_t, tgt_v = dr_t, dr_v
            if tgt_t is not None:
                for lay in self.stack:
                    if not it.IsOnLayer(lay):
                        continue
                    if lay in tgt_t:
                        self.draw_poly(tgt_t[lay], self.grown(it, lay, trk_grow))
                    self.draw_poly(tgt_v, self.grown(it, lay, via_grow))
            drill = 0.0
            if it.Type() == pcbnew.PCB_PAD_T and it.HasHole():
                drill = self.mm(max(it.GetDrillSize().x, it.GetDrillSize().y))
            elif it.Type() == pcbnew.PCB_VIA_T:
                drill = self.mm(it.GetDrillValue())
            if drill > 0:                      # hole to hole, own net too
                self.circle(dr_v, it.GetPosition(), drill / 2 + hole_grow)
                if tgt_t is not None:
                    for lay in self.layers:
                        self.circle(tgt_t[lay], it.GetPosition(), drill / 2 + clr + w / 2 + MARGIN)
        for z in self.b.Zones():               # rule areas only: copper fills are refilled afterwards
            if not z.GetIsRuleArea():
                continue
            for lay in self.stack:
                if z.IsOnLayer(lay):
                    if z.GetDoNotAllowTracks() and lay in dr_t:
                        self.draw_poly(dr_t[lay], z.Outline())
                    if z.GetDoNotAllowVias():
                        self.draw_poly(dr_v, z.Outline())
        bx0, by0, bx1, by1 = self.board
        for im, bw in [(t_imgs[lay], self.edge_clr + w / 2 + MARGIN) for lay in self.layers] + \
                      [(v_img, self.edge_clr + self.via_d / 2 + MARGIN)]:
            dr = ImageDraw.Draw(im)
            for ex0, ey0, ex1, ey1 in ((bx0, by0, bx1, by0 + bw), (bx0, by1 - bw, bx1, by1),
                                       (bx0, by0, bx0 + bw, by1), (bx1 - bw, by0, bx1, by1)):
                dr.rectangle(((ex0 - self.x0) / PITCH, (ey0 - self.y0) / PITCH,
                              (ex1 - self.x0) / PITCH, (ey1 - self.y0) / PITCH), fill=1)
        t = np.stack([np.array(t_imgs[lay], dtype=bool) for lay in self.layers])
        return t, np.array(v_img, dtype=bool)

    def avoid_cost(self, names):
        """Extra cost for a track that would run under or over the copper of these nets (switch nodes, pairs, sense lines): it cuts
        the ground beneath them. None when the board has no such net. A detour is taken when there is one; with
        none the connection is still made."""
        import numpy as np
        from PIL import ImageDraw
        want = {v for n in names or [] for v in (n.lstrip("/"), n.lstrip("/").replace("/", "_"))}
        items = [it for it in self.pads + list(self.b.GetTracks()) if it.GetNetname().lstrip("/") in want]
        if not items:
            return None
        out = np.zeros((len(self.layers), self.ny, self.nx))
        for k, lay in enumerate(self.layers):
            im = self.img()
            dr = ImageDraw.Draw(im)
            for it in items:
                for o in self.stack:
                    if o != lay and it.IsOnLayer(o):
                        self.draw_poly(dr, self.grown(it, o, AVOID_MM + self.width / 2))
            out[k][np.array(im, dtype=bool)] = AVOID_COST
        return out

    def own_pads(self, net):
        """The net's own pad copper, shrunk by half a track width: free for its tracks (at a fine pitch the
        neighbours' grown outline covers the whole pad; a track centred there stays inside the pad)."""
        import numpy as np
        from PIL import ImageDraw
        from PIL import ImageFilter
        own = {lay: self.img() for lay in self.layers}
        for p in self.pads:
            if p.GetNetCode() == net:
                for lay in self.layers:
                    if p.IsOnLayer(lay):
                        self.draw_poly(ImageDraw.Draw(own[lay]), self.grown(p, lay, 0.0))
        k = 2 * int(math.ceil((self.width / 2) / PITCH)) + 1      # eroded: a track centred here stays inside
        return np.stack([np.array(own[lay].convert("L").filter(ImageFilter.MinFilter(k)), dtype=np.uint8) > 0
                         for lay in self.layers])

    def cells_of(self, items, blocked):
        import numpy as np
        from PIL import ImageDraw
        out = set()
        for item in items:
            for lay in self.layers:
                if not item.IsOnLayer(lay):
                    continue
                im = self.img()
                self.draw_poly(ImageDraw.Draw(im), self.grown(item, lay, 0.0))
                ys, xs = np.nonzero(np.array(im, dtype=bool) & ~blocked[self.li[lay]])
                out |= {(int(x), int(y), self.li[lay]) for x, y in zip(xs, ys)}
        return out

    # ---- search
    def astar(self, blocked, vblock, src, dst, cost=None, vcost=None, limit=3_000_000):
        """Cheapest path from any src cell to any dst cell; cost / vcost: extra cost per cell [L, ny, nx] for a
        track / a via there, or None."""
        import numpy as np
        tx, ty = [c[0] for c in dst], [c[1] for c in dst]
        tb = (min(tx), min(ty), max(tx), max(ty))

        def h(x, y):
            dx = max(tb[0] - x, 0, x - tb[2])
            dy = max(tb[1] - y, 0, y - tb[3])
            return max(dx, dy) + (math.sqrt(2) - 1) * min(dx, dy)

        L, ny, nx = blocked.shape
        g = np.full((L, ny, nx), float("inf"))
        par, pq = {}, []
        for c in src:
            g[c[2], c[1], c[0]] = 0.0
            heapq.heappush(pq, (h(c[0], c[1]), 0.0, c))
        r2 = math.sqrt(2)
        moves = ((1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0),
                 (1, 1, r2), (1, -1, r2), (-1, 1, r2), (-1, -1, r2))
        expanded = 0
        while pq:
            _, gc, c = heapq.heappop(pq)
            x, y, lz = c
            if gc > g[lz, y, x]:
                continue
            if c in dst:
                path = [c]
                while path[-1] in par:
                    path.append(par[path[-1]])
                return path[::-1], expanded
            expanded += 1
            if expanded > limit:
                break
            for dx, dy, st in moves:
                X, Y = x + dx, y + dy
                if not (0 <= X < nx and 0 <= Y < ny) or blocked[lz, Y, X]:
                    continue
                if dx and dy and (blocked[lz, y, X] or blocked[lz, Y, x]):
                    continue
                ng = gc + st * (1.0 + (cost[lz, Y, X] if cost is not None else 0.0))
                if ng < g[lz, Y, X]:
                    g[lz, Y, X] = ng
                    par[(X, Y, lz)] = c
                    heapq.heappush(pq, (ng + h(X, Y), ng, (X, Y, lz)))
            if not vblock[y, x]:
                for lo in range(L):
                    if lo == lz or blocked[lo, y, x]:
                        continue
                    extra = 0.0 if vcost is None else max(vcost[lo, y, x], vcost[lz, y, x])
                    ng = gc + VIA_COST * (1.0 + extra)
                    if ng < g[lo, y, x]:
                        g[lo, y, x] = ng
                        par[(x, y, lo)] = c
                        heapq.heappush(pq, (ng + h(x, y), ng, (x, y, lo)))
        return None, expanded

    # ---- output
    def xy(self, c):
        return self.pcbnew.VECTOR2I(self.MM(self.x0 + c[0] * PITCH), self.MM(self.y0 + c[1] * PITCH))

    def segments(self, path):
        """[('via', cell) | ('track', layer index, start cell, end cell)] with collinear steps merged."""
        out, k = [], 0
        while k < len(path) - 1:
            c = path[k]
            if path[k + 1][2] != c[2]:
                out.append(("via", c))
                k += 1
                continue
            d = (path[k + 1][0] - c[0], path[k + 1][1] - c[1])
            j = k + 1
            while j + 1 < len(path) and path[j + 1][2] == c[2] and \
                    (path[j + 1][0] - path[j][0], path[j + 1][1] - path[j][1]) == d:
                j += 1
            out.append(("track", c[2], c, path[j]))
            k = j
        return out

    def add(self, path, net) -> tuple[int, int, float]:
        pcbnew = self.pcbnew
        n_tr = n_via = 0
        length = 0.0
        for s in self.segments(path):
            if s[0] == "via":
                v = pcbnew.PCB_VIA(self.b)
                v.SetPosition(self.xy(s[1]))
                v.SetWidth(self.MM(self.via_d))
                v.SetDrill(self.MM(self.via_drill))
                v.SetNetCode(net)
                self.b.Add(v)
                n_via += 1
            else:
                _, lz, c0, c1 = s
                t = pcbnew.PCB_TRACK(self.b)
                t.SetStart(self.xy(c0))
                t.SetEnd(self.xy(c1))
                t.SetWidth(self.MM(self.width))
                t.SetLayer(self.layers[lz])
                t.SetNetCode(net)
                self.b.Add(t)
                n_tr += 1
                length += math.dist(c0[:2], c1[:2]) * PITCH
        return n_tr, n_via, length

    def keep_out_of(self, path):
        """Where another net may not put (a track centre, a via centre) near this path, per layer."""
        import numpy as np
        from PIL import ImageDraw
        w, c, v = self.width, self.clr, self.via_d
        r_tt = (w + c + MARGIN) / PITCH                # track ↔ track centre distance
        r_tv = (v / 2 + c + w / 2 + MARGIN) / PITCH    # track ↔ via
        r_vv = (v + c + MARGIN) / PITCH                # via ↔ via
        out = []
        for r_trk, r_via in ((r_tt, r_tv), (r_tv, r_vv)):
            imgs = [self.img() for _ in self.layers]
            drs = [ImageDraw.Draw(im) for im in imgs]
            for s in self.segments(path):
                if s[0] == "via":
                    x, y = s[1][0], s[1][1]
                    for dr in drs:
                        dr.ellipse((x - r_via, y - r_via, x + r_via, y + r_via), fill=1)
                else:
                    _, lz, c0, c1 = s
                    drs[lz].line((c0[0], c0[1], c1[0], c1[1]), fill=1, width=int(2 * r_trk) + 1)
                    for q in (c0, c1):
                        drs[lz].ellipse((q[0] - r_trk, q[1] - r_trk, q[0] + r_trk, q[1] + r_trk), fill=1)
            out.append(np.stack([np.array(im, dtype=bool) for im in imgs]))
        return out[0], out[1]


def _items_box(mm, items):
    xs = [mm(i.GetPosition().x) for i in items]
    ys = [mm(i.GetPosition().y) for i in items]
    return min(xs), min(ys), max(xs), max(ys)


def _route_one(a: dict) -> dict:
    import pcbnew
    b = pcbnew.LoadBoard(a["in"])
    ia, ib = (_item(b, u) for u in (a["a"], a["b"]))
    net = ia.GetNetCode()
    if net <= 0 or ib.GetNetCode() != net:
        return {"ok": False, "why": "items not on one net"}
    G = _Grid(b, a, _items_box(pcbnew.ToMM, (ia, ib)))
    blocked, vblock = G.obstacles({net})
    blocked &= ~G.own_pads(net)
    src, dst = G.cells_of([ia], blocked), G.cells_of([ib], blocked)
    if not src or not dst:
        return {"ok": False, "why": "an end has no free grid cell"}
    cost = G.avoid_cost(a.get("avoid"))
    path, expanded = G.astar(blocked, vblock, src, dst, cost=cost, vcost=cost)
    if path is None:
        return {"ok": False, "why": "no path", "expanded": expanded}
    n_tr, n_via, length = G.add(path, net)
    pcbnew.ZONE_FILLER(b).Fill(b.Zones())
    b.Save(a["out"])
    return {"ok": True, "tracks": n_tr, "vias": n_via, "length_mm": round(length, 2), "expanded": expanded}


def _item(b, uuid: str):
    """Board item by UUID: BOARD.GetItem up to KiCad 9, ResolveItem from 10."""
    import pcbnew
    get = getattr(b, "ResolveItem", None) or b.GetItem
    return get(pcbnew.KIID(uuid)).Cast()


def _islands(b, net):
    """Connected copper groups of one net (pads, tracks, vias; same-net zones join what they touch)."""
    import pcbnew
    items = [p for f in b.GetFootprints() for p in f.Pads() if p.GetNetCode() == net] + \
            [t for t in b.GetTracks() if t.GetNetCode() == net] + \
            [z for z in b.Zones() if z.GetNetCode() == net and not z.GetIsRuleArea()]
    parent = list(range(len(items)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    layers = list(b.GetEnabledLayers().CuStack())
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            if find(i) == find(j):
                continue
            for lay in layers:
                if items[i].IsOnLayer(lay) and items[j].IsOnLayer(lay):
                    si = items[i].GetEffectiveShape(lay)
                    sj = items[j].GetEffectiveShape(lay)
                    if si.Collide(sj, 0):
                        parent[find(i)] = find(j)
                        break
    groups = {}
    for i, it in enumerate(items):
        if it.Type() != pcbnew.PCB_ZONE_T:
            groups.setdefault(find(i), []).append(it)
    return [g for g in groups.values() if g]


def _negotiate(a: dict) -> dict:
    """Rip the other nets' copper next to the open connection's pads, then route every resulting open
    connection of the involved nets together (PathFinder negotiation)."""
    import numpy as np
    import pcbnew
    from hardforge.route.pcbops import XTAL_FP
    b = pcbnew.LoadBoard(a["in"])
    ia, ib = (_item(b, u) for u in (a["a"], a["b"]))
    net = ia.GetNetCode()
    if net <= 0 or ib.GetNetCode() != net:
        return {"ok": False, "why": "items not on one net"}
    pour = b.FindNet(a.get("pour_net", "GND"))
    keep = {p.GetNetCode() for f in b.GetFootprints()                # crystal nets and the pour are never ripped
            if XTAL_FP.search(f.GetFPID().GetLibItemName().wx_str()) for p in f.Pads()}
    if pour:
        keep.add(pour.GetNetCode())
    r = pcbnew.FromMM(float(a["rip_mm"]))
    nets = {net}
    for t in list(b.GetTracks()):
        if t.GetNetCode() == net or t.GetNetCode() in keep:
            continue
        sh = t.GetEffectiveShape(t.GetLayer() if t.Type() != pcbnew.PCB_VIA_T else pcbnew.F_Cu)
        if any(sh.Collide(pcbnew.SHAPE_CIRCLE(e.GetPosition(), r), 0) for e in (ia, ib)
               if e.Type() == pcbnew.PCB_PAD_T):
            nets.add(t.GetNetCode())
            b.Delete(t)
    # connections: join each net's islands in a chain, nearest pair first
    conns = []
    for n in sorted(nets):
        isl = _islands(b, n)
        while len(isl) > 1:
            best = None
            for i in range(1, len(isl)):
                d = min((p.GetPosition() - q.GetPosition()).EuclideanNorm() for p in isl[0] for q in isl[i])
                if best is None or d < best[0]:
                    best = (d, i)
            conns.append((n, isl[0], isl[best[1]]))
            isl[0] = isl[0] + isl.pop(best[1])
    if not conns:
        return {"ok": False, "why": "nothing open after rip-up"}
    allitems = [i for _, s, t in conns for i in s + t]
    G = _Grid(b, a, _items_box(pcbnew.ToMM, allitems))
    owner = {n: ({lay: G.img() for lay in G.layers}, G.img()) for n in nets}
    base, vbase = G.obstacles(nets, owner)
    own_t = {n: np.stack([np.array(owner[n][0][lay], dtype=bool) for lay in G.layers]) for n in nets}
    own_v = {n: np.array(owner[n][1], dtype=bool) for n in nets}
    masks = {}
    for n in nets:                             # fixed copper of the other involved nets blocks this one
        bl, vb = base.copy(), vbase.copy()
        for m in nets:
            if m != n:
                bl |= own_t[m]
                vb |= own_v[m]
        masks[n] = (bl & ~G.own_pads(n), vb)
    ends = []
    for n, s, t in conns:
        bl = masks[n][0]
        src, dst = G.cells_of(s, bl), G.cells_of(t, bl)
        if not src or not dst:
            return {"ok": False, "why": "an end has no free grid cell", "nets": len(nets)}
        ends.append((src, dst))
    shape = base.shape
    hist = np.zeros(shape)
    paths = [None] * len(conns)
    keep_t = [np.zeros(shape, dtype=bool) for _ in conns]
    keep_v = [np.zeros(shape, dtype=bool) for _ in conns]
    pres = 0.5
    rounds = 0
    for rounds in range(1, NEGOTIATE_ROUNDS + 1):
        for k, (n, _, _) in enumerate(conns):
            ot, ov = np.zeros(shape), np.zeros(shape)
            for j, (m, _, _) in enumerate(conns):
                if m != n and paths[j] is not None:
                    ot += keep_t[j]
                    ov += keep_v[j]
            path, _ = G.astar(masks[n][0], masks[n][1], ends[k][0], ends[k][1],
                              cost=pres * ot + hist, vcost=pres * ov + hist, limit=1_500_000)
            if path is None:
                return {"ok": False, "why": "no path", "round": rounds, "nets": len(nets)}
            paths[k] = path
            keep_t[k], keep_v[k] = G.keep_out_of(path)
        clash = np.zeros(shape, dtype=bool)
        for k, (n, _, _) in enumerate(conns):
            trk = np.zeros(shape, dtype=bool)
            via = np.zeros(shape, dtype=bool)
            for s in G.segments(paths[k]):
                if s[0] == "via":
                    via[:, s[1][1], s[1][0]] = True
            for c in paths[k]:
                trk[c[2], c[1], c[0]] = True
            for j, (m, _, _) in enumerate(conns):
                if m != n:
                    clash |= (trk & keep_t[j]) | (via & keep_v[j])
        if not clash.any():
            break
        hist += clash * 1.0
        pres *= 2.0
    else:
        return {"ok": False, "why": "no agreement", "rounds": rounds, "nets": len(nets)}
    n_tr = n_via = 0
    for (n, _, _), path in zip(conns, paths):
        t_, v_, _ = G.add(path, n)
        n_tr += t_
        n_via += v_
    pcbnew.ZONE_FILLER(b).Fill(b.Zones())
    b.Save(a["out"])
    return {"ok": True, "tracks": n_tr, "vias": n_via, "rounds": rounds, "nets": len(nets),
            "connections": len(conns)}


def finish(pcb_in, pcb_out, fab: dict | None = None, pour_net: str = "GND", max_conn: int = 6,
           negotiate: bool = False, avoid: list | None = None) -> dict:
    """Route the open connections of a routed board one by one; each kept only if KiCad DRC agrees (fewer open
    connections, no new error). Writes pcb_out (a copy of pcb_in when nothing was kept).

    avoid: critical nets (emc.critical_nets) a new track should not run under.
    negotiate: when an end is boxed in, also try the negotiated local reroute. Off by default: on the gateway
    example (4–11 nets ripped within 1–3.5 mm of the MCU pin, 30 rounds) it never converged — the MCU's
    surroundings are at capacity. Single mode alone: 45 routed boards, open 90 → 81, no DRC error added."""
    import os
    import shutil
    import subprocess
    from pathlib import Path

    # needed by the subprocess below, whose failures only mean "no path": without them every connection would
    # quietly stay open (the Docker image shipped that way until 23 Dec), so a missing package stops here
    import numpy  # noqa: F401
    import PIL  # noqa: F401

    from hardforge.route import freeroute as F
    fab = fab or {}
    nc = (fab.get("netclasses") or {}).get("Default", {})
    rules = fab.get("rules") or {}
    base = {"width": float(nc.get("track_width", 0.2)), "clearance": float(nc.get("clearance", 0.2)),
            "via": float(nc.get("via_diameter", 0.6)), "drill": float(nc.get("via_drill", 0.3)),
            "edge": float(rules.get("min_copper_edge_clearance", 0.3)),
            "hole_to_hole": float(rules.get("min_hole_to_hole", 0.5)), "pour_net": pour_net, "avoid": avoid or []}
    pcb_in, pcb_out = Path(pcb_in), Path(pcb_out)
    work = pcb_out.parent / "finish_work"
    work.mkdir(parents=True, exist_ok=True)
    cur = work / "cur.kicad_pcb"
    shutil.copy(pcb_in, cur)
    pro = pcb_in.with_suffix(".kicad_pro")
    if pro.exists():
        F._copy_pro(pro, cur)

    def state(p):
        d = F._drc(p)
        errs = sum(1 for v in d["violations"] if v["severity"] == "error")
        return d, errs, d.get("unconnected_items", [])

    root = Path(__file__).resolve().parents[2]
    env = dict(os.environ, PYTHONPATH=str(root) + os.pathsep + os.environ.get("PYTHONPATH", ""))

    def op(src, out, pair, **kw):
        r = subprocess.run([sys.executable, "-m", "hardforge.route.finish",
                            json.dumps({**base, **kw, "in": str(src), "out": str(out), "a": pair[0], "b": pair[1]})],
                           capture_output=True, text=True, env=env, timeout=1800)
        line = next((ln for ln in reversed(r.stdout.splitlines()) if ln.startswith("{")), None)
        res = json.loads(line) if line else {"ok": False, "why": (r.stderr or "")[-300:]}
        if res.get("ok") and pro.exists():
            F._copy_pro(pro, out)
        return res

    d, errs, opens = state(cur)
    start_open, tried, kept = len(opens), [], []
    for _ in range(max_conn):
        done = {t["pair"] for t in tried}
        cand = [u for u in opens if len(u["items"]) >= 2 and
                (u["items"][0]["uuid"], u["items"][1]["uuid"]) not in done]
        if not cand:
            break
        u = cand[0]
        pair = (u["items"][0]["uuid"], u["items"][1]["uuid"])
        rec = {"pair": pair, "net": u["items"][0]["description"].split("[")[-1].split("]")[0]}
        attempts = [("single", {})] + ([("negotiate", {"rip_mm": r}) for r in RIP_MM] if negotiate else [])
        for mode, kw in attempts:
            trial = work / f"t{len(tried)}_{mode}{kw.get('rip_mm', '')}.kicad_pcb"
            res = op(cur, trial, pair, mode=mode, **kw)
            rec.setdefault("attempts", []).append({"mode": mode, **kw, **{k: v for k, v in res.items()
                                                                          if k in ("ok", "why", "nets")}})
            if not res.get("ok"):
                continue
            d2, e2, o2 = state(trial)
            rec["attempts"][-1].update({"errors_after": e2, "open_after": len(o2)})
            if e2 <= errs and len(o2) < len(opens):
                shutil.copy(trial, cur)
                errs, opens = e2, o2
                rec["kept"] = mode
                kept.append(rec)
                break
        tried.append(rec)
    shutil.copy(cur, pcb_out)
    return {"open_before": start_open, "open_after": len(opens), "errors": errs,
            "kept": len(kept), "tried": [{k: v for k, v in t.items() if k != "pair"} for t in tried]}


if __name__ == "__main__":
    args = json.loads(sys.argv[1])
    fn = _negotiate if args.get("mode") == "negotiate" else _route_one
    print(json.dumps(fn(args)), flush=True)
