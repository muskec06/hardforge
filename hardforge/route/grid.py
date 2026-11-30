"""Routability check (M3.0): grid router over the board's signal layers (top, bottom and, on 4 layers, the
inner signal layer; a plane layer is not routed), A* per connection inside PathFinder
negotiated congestion. Not the final router — it answers "does this placement route?"
and points at the congested spots, so the placer can react.

Grid pitch = track + clearance (one track per cell). Pads of other nets are blocked
with their clearance halo (SMD: top layer, THT: all); the on-board antenna keep-out
blocks every layer; ground nets are left to the copper pour (one via per pad is
checked for room). Bottom-layer cells cost more so the bottom stays mostly a ground
plane; a via costs a few cells.
"""
from __future__ import annotations

import heapq
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from hardforge.eda.pcb_preview import read_board
from hardforge.place.spec import is_ground


@dataclass
class RouteResult:
    connections: int
    routed: int
    failed: list[str]
    overflow_cells: int
    iterations: int
    length_mm: float
    vias: int
    bottom_share: float               # fraction of track length on B.Cu
    gnd_pads_without_via_room: list[str]
    hot_cells: list[tuple[float, float]] = field(default_factory=list)   # board mm, most contested
    paths: dict = field(default_factory=dict)                            # net -> [[(layer,x,y),...]]

    @property
    def ok(self) -> bool:
        return not self.failed and self.overflow_cells == 0


class GridRouter:
    VIA_COST = 6.0
    BOTTOM_COST = 1.8
    INNER_COST = 1.3      # an inner signal layer (4 layers: In2 with a ground pour; In1 is the plane)

    def __init__(self, pcb: Path, track: float = 0.2, clearance: float = 0.2, edge_clear: float = 0.3,
                 keepouts: list | None = None, inner: int = 0):
        """inner: routable inner signal layers (layer indices 2..), besides top (0) and bottom (1)."""
        self.NL = 2 + max(0, int(inner))
        self.b = read_board(pcb)
        ex = [v for e in self.b["edges"] for v in (e[0], e[2])]
        ey = [v for e in self.b["edges"] for v in (e[1], e[3])]
        self.x0, self.y0, self.x1, self.y1 = min(ex), min(ey), max(ex), max(ey)
        self.p = track + clearance
        self.nx = int((self.x1 - self.x0) / self.p)
        self.ny = int((self.y1 - self.y0) / self.p)
        self.halo = clearance + track / 2
        n = self.nx * self.ny
        self.block = [bytearray(n) for _ in range(self.NL)]          # 1 = blocked for every net
        self.owner: list[dict[int, str]] = [{} for _ in range(self.NL)]  # cell -> net allowed (pad copper)
        m = edge_clear + track / 2
        for j in range(self.ny):
            for i in range(self.nx):
                x, y = self.xy(i, j)
                if x - self.x0 < m or self.x1 - x < m or y - self.y0 < m or self.y1 - y < m:
                    for L in range(self.NL):
                        self.block[L][self.id(i, j)] = 1
        for k in keepouts or []:
            for c in self.cells_in((k[0], k[1], k[2], k[3]), 0.0):
                for L in range(self.NL):
                    self.block[L][c] = 1
        self.terminals: dict[str, list[list[tuple[int, int]]]] = {}   # net -> pads -> [(layer, cell)]
        self.pad_names: dict[str, list[str]] = {}
        halo_cells: list[tuple[int, int, str]] = []
        for f in self.b["footprints"]:
            for pd in f["pads"]:
                tht = bool(pd.get("tht"))
                layers = tuple(range(self.NL)) if tht else ((0,) if pd["front"] else (1,))
                r = (pd["x"] - pd["w"] / 2, pd["y"] - pd["h"] / 2, pd["x"] + pd["w"] / 2, pd["y"] + pd["h"] / 2)
                net = pd["net"] if pd["net"] and not pd["net"].startswith("unconnected-") else ""
                own = self.cells_in(r, 0.0) or [self.nearest(pd["x"], pd["y"])]
                for L in layers:
                    for c in self.cells_in(r, self.halo):
                        halo_cells.append((L, c, net))
                if net:
                    self.terminals.setdefault(net, []).append([(L, c) for L in layers for c in own])
                    self.pad_names.setdefault(net, []).append(f"{f['ref']}.{pd['num']}")
                    for L in layers:
                        for c in own:
                            self.owner[L][c] = net
        # halo: blocked unless the cell is copper of the same net
        self.halo_net: list[dict[int, set]] = [{} for _ in range(self.NL)]
        for L, c, net in halo_cells:
            self.halo_net[L].setdefault(c, set()).add(net)

    # ---- grid helpers
    def id(self, i, j):
        return j * self.nx + i

    def ij(self, c):
        return c % self.nx, c // self.nx

    def xy(self, i, j):
        return self.x0 + (i + 0.5) * self.p, self.y0 + (j + 0.5) * self.p

    def nearest(self, x, y):
        i = min(self.nx - 1, max(0, int((x - self.x0) / self.p)))
        j = min(self.ny - 1, max(0, int((y - self.y0) / self.p)))
        return self.id(i, j)

    def cells_in(self, r, grow):
        i0 = max(0, int(math.floor((r[0] - grow - self.x0) / self.p - 0.5)))
        i1 = min(self.nx - 1, int(math.ceil((r[2] + grow - self.x0) / self.p - 0.5)))
        j0 = max(0, int(math.floor((r[1] - grow - self.y0) / self.p - 0.5)))
        j1 = min(self.ny - 1, int(math.ceil((r[3] + grow - self.y0) / self.p - 0.5)))
        out = []
        for j in range(j0, j1 + 1):
            for i in range(i0, i1 + 1):
                x, y = self.xy(i, j)
                if r[0] - grow <= x <= r[2] + grow and r[1] - grow <= y <= r[3] + grow:
                    out.append(self.id(i, j))
        return out

    def free(self, L, c, net):
        if self.block[L][c]:
            return False
        o = self.owner[L].get(c)
        if o is not None:
            return o == net
        h = self.halo_net[L].get(c)
        return h is None or h <= {net}

    # ---- routing
    def _astar(self, net, srcs, dsts, occ, hist, pres):
        dset = set(dsts)
        tx = [self.ij(c)[0] for _, c in dsts]
        ty = [self.ij(c)[1] for _, c in dsts]
        bx0, bx1, by0, by1 = min(tx), max(tx), min(ty), max(ty)

        def h(c):
            i, j = self.ij(c)
            return max(0, bx0 - i, i - bx1) + max(0, by0 - j, j - by1)

        g = {}
        prev = {}
        pq = []
        for s in srcs:
            g[s] = 0.0
            heapq.heappush(pq, (h(s[1]), 0.0, s))
        while pq:
            f, gc, node = heapq.heappop(pq)
            if gc > g.get(node, 1e18):
                continue
            if node in dset:
                path = [node]
                while path[-1] in prev:
                    path.append(prev[path[-1]])
                return path[::-1]
            L, c = node
            i, j = self.ij(c)
            nbrs = []
            if i > 0:
                nbrs.append((L, c - 1))
            if i < self.nx - 1:
                nbrs.append((L, c + 1))
            if j > 0:
                nbrs.append((L, c - self.nx))
            if j < self.ny - 1:
                nbrs.append((L, c + self.nx))
            nbrs += [(o, c) for o in range(self.NL) if o != L]
            for nb in nbrs:
                NL, nc = nb
                if not self.free(NL, nc, net):
                    continue
                if NL != L:
                    if not self.free(L, c, net) or not self.free(NL, c, net):
                        continue
                    step = self.VIA_COST
                else:
                    step = self.BOTTOM_COST if NL == 1 else self.INNER_COST if NL >= 2 else 1.0
                others = occ[NL].get(nc)
                n_other = 0 if not others else len(others - {net})
                cost = (step + hist[NL].get(nc, 0.0)) * (1.0 + pres * n_other)
                ng = gc + cost
                if ng < g.get(nb, 1e18):
                    g[nb] = ng
                    prev[nb] = node
                    heapq.heappush(pq, (ng + h(nc), ng, nb))
        return None

    def connections(self):
        """MST over the pads of each non-ground net -> 2-pad connections."""
        out = []
        for net, pads in self.terminals.items():
            if is_ground(net) or len(pads) < 2:
                continue
            cen = []
            for cells in pads:
                xs = [self.xy(*self.ij(c))[0] for _, c in cells]
                ys = [self.xy(*self.ij(c))[1] for _, c in cells]
                cen.append((sum(xs) / len(xs), sum(ys) / len(ys)))
            inside, best = {0}, {k: (math.dist(cen[0], cen[k]), 0) for k in range(1, len(pads))}
            while best:
                k = min(best, key=lambda q: best[q][0])
                out.append((net, best[k][1], k))
                inside.add(k)
                del best[k]
                for q in best:
                    d = math.dist(cen[k], cen[q])
                    if d < best[q][0]:
                        best[q] = (d, k)
        return out

    def route(self, max_iter: int = 20) -> RouteResult:
        conns = self.connections()
        hist = [{} for _ in range(self.NL)]
        pres = 0.5
        paths: dict[int, list] = {}
        it = 0
        for it in range(1, max_iter + 1):
            occ: list[dict[int, set]] = [{} for _ in range(self.NL)]
            for k, path in paths.items():
                for L, c in path:
                    occ[L].setdefault(c, set()).add(conns[k][0])
            for k, (net, a, b) in enumerate(conns):
                if k in paths:                                   # rip up and reroute this connection
                    occ = self._occ_without(paths, conns, k)
                srcs = self.terminals[net][a]
                dsts = self.terminals[net][b]
                p = self._astar(net, srcs, dsts, occ, hist, pres)
                if p is None:
                    paths.pop(k, None)
                    continue
                paths[k] = p
                for L, c in p:
                    occ[L].setdefault(c, set()).add(net)
            over = [(L, c) for L in range(self.NL) for c, s in occ[L].items() if len(s) > 1]
            if not over and len(paths) == len(conns):
                break
            for L, c in over:
                hist[L][c] = hist[L].get(c, 0.0) + 1.0
            pres *= 1.6
        occ = self._occ_without(paths, conns, None)
        over = [(L, c) for L in range(self.NL) for c, s in occ[L].items() if len(s) > 1]
        failed = [f"{conns[k][0]}: {self.pad_names[conns[k][0]][conns[k][1]]}→{self.pad_names[conns[k][0]][conns[k][2]]}"
                  for k in range(len(conns)) if k not in paths]
        length = vias = bottom = 0
        by_net: dict[str, list] = {}
        for k, p in paths.items():
            by_net.setdefault(conns[k][0], []).append([(L, *self.xy(*self.ij(c))) for L, c in p])
            for (L1, c1), (L2, c2) in zip(p, p[1:]):
                if L1 != L2:
                    vias += 1
                else:
                    length += self.p
                    bottom += self.p if L1 == 1 else 0
        hot = sorted(((hist[L].get(c, 0), c) for L in range(self.NL) for c in hist[L]), reverse=True)[:8]
        return RouteResult(len(conns), len(paths), failed, len(over), it, round(length, 1), vias,
                           round(bottom / length, 3) if length else 0.0, self._gnd_via_room(),
                           [self.xy(*self.ij(c)) for _, c in hot], by_net)

    def _occ_without(self, paths, conns, skip):
        occ: list[dict[int, set]] = [{} for _ in range(self.NL)]
        for k, path in paths.items():
            if k == skip:
                continue
            for L, c in path:
                occ[L].setdefault(c, set()).add(conns[k][0])
        return occ

    def _gnd_via_room(self) -> list[str]:
        """Ground pads on the top layer need a via within ~1 mm to reach the pour."""
        bad = []
        reach = max(1, int(round(1.0 / self.p)))
        for net, pads in self.terminals.items():
            if not is_ground(net):
                continue
            for name, cells in zip(self.pad_names[net], pads):
                if any(L == 1 for L, _ in cells):
                    continue                      # THT / bottom pad touches the pour directly
                ok = False
                for _, c in cells:
                    i, j = self.ij(c)
                    for dj in range(-reach, reach + 1):
                        for di in range(-reach, reach + 1):
                            ii, jj = i + di, j + dj
                            if 0 <= ii < self.nx and 0 <= jj < self.ny:
                                cc = self.id(ii, jj)
                                if all(self.free(L, cc, net) for L in range(self.NL)):
                                    ok = True
                                    break
                        if ok:
                            break
                    if ok:
                        break
                if not ok:
                    bad.append(name)
        return bad


def check(pcb: Path, fab: dict, keepouts: list | None = None, max_iter: int = 20) -> RouteResult:
    nc = fab.get("netclasses", {}).get("Default", {})
    r = fab.get("rules", {})
    from hardforge.eda.kicad_pcb import copper_layers
    inner = sum(1 for _, name, kind in copper_layers(fab) if kind == "signal" and name.startswith("In"))
    router = GridRouter(pcb, track=float(nc.get("track_width", 0.2)),
                        clearance=float(nc.get("clearance", 0.2)),
                        edge_clear=float(r.get("min_copper_edge_clearance", 0.3)), keepouts=keepouts, inner=inner)
    return router.route(max_iter)


def antenna_keepouts(pcb: Path, compiled, spec: Optional[dict] = None) -> list:
    """On-board copper keep-out of RF modules: the antenna strip and its side wings."""
    from hardforge.place.engine import build_geometry, rot_rect
    b = read_board(pcb)
    fps = {f["ref"]: f for f in b["footprints"]}
    out = []
    for g in build_geometry(compiled, {}, spec=spec):
        if not g.antenna or g.ref not in fps:
            continue
        f = fps[g.ref]
        bw = g.rect[2] - g.rect[0]
        bh = g.rect[3] - g.rect[1]
        for k in g.keepouts:
            if (k[2] - k[0]) > bw + 4 or (k[3] - k[1]) > bh + 4:          # wings, not the module itself
                r = rot_rect(k, int(round(f["rot"])) % 360)
                out.append((f["x"] + r[0], f["y"] + r[1], f["x"] + r[2], f["y"] + r[3]))
    return out
