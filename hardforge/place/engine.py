"""Placement engine (M2.4): simulated annealing over footprint positions and rotations,
then legalisation. Deterministic for a given seed.

Cost = weighted wire length (HPWL per net; GND light because it becomes a plane)
     + overlap and out-of-board area (hard, large weight)
     + block rules from the library (near / edge_near / hot_loop / noisy)
Edge parts (connectors, antenna modules) live on the board perimeter: they slide along
an edge or jump to another edge, always facing outwards, flush with the edge.

Geometry is in board coordinates (mm, origin top-left, y down). A footprint rotation r
(0/90/180/270, KiCad: counter-clockwise on screen) maps a local point (x, y) to
(x cos r + y sin r, -x sin r + y cos r).
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Optional

from hardforge.circuit.library import default_library
from hardforge.eda.kicad_lib import load_footprint

EDGES = ("top", "right", "bottom", "left")
# rotation that turns local +y into the outward normal of each edge
_ROT_FOR_PLUS_Y = {"bottom": 0, "right": 90, "top": 180, "left": 270}


def rot_pt(x: float, y: float, r: int) -> tuple[float, float]:
    r %= 360
    if r == 0:
        return x, y
    if r == 90:
        return y, -x
    if r == 180:
        return -x, -y
    return -y, x


def rot_rect(rc, r: int):
    a = rot_pt(rc[0], rc[1], r)
    b = rot_pt(rc[2], rc[3], r)
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]))


def _overlap(a, b, gap=0.0) -> float:
    w = min(a[2], b[2]) - max(a[0], b[0]) + gap
    if w <= 0:
        return 0.0
    h = min(a[3], b[3]) - max(a[1], b[1]) + gap
    return w * h if h > 0 else 0.0


def rect_dist(a, b) -> float:
    dx = max(0.0, max(a[0], b[0]) - min(a[2], b[2]))
    dy = max(0.0, max(a[1], b[1]) - min(a[3], b[3]))
    return math.hypot(dx, dy)


def _outside(a, W, H, m) -> float:
    inner_w = max(0.0, min(a[2], W - m) - max(a[0], m))
    inner_h = max(0.0, min(a[3], H - m) - max(a[1], m))
    return (a[2] - a[0]) * (a[3] - a[1]) - inner_w * inner_h


# ---------------------------------------------------------------- part model
@dataclass
class Geo:
    ref: str
    instance: str
    lib_id: str
    rect: tuple                 # local placement rect (courtyard, or body+0.5 for envelope parts)
    keepouts: list              # local keep-out rects (envelope parts)
    pads: list                  # (number, x, y, w, h, net)
    edge: bool = False
    out_dir: str = "+y"         # local direction that must face outwards (edge parts)
    out_face: float = 0.0       # local coordinate of the outward face along out_dir
    antenna: list = field(default_factory=list)   # local antenna area (body ∩ keep-out wings)
    fixed_edge: Optional[str] = None             # board intent: this edge only


def _out_dir(fp) -> tuple[str, float]:
    """Outward side of an edge part: an envelope extends towards it; otherwise it is the
    side where the body reaches furthest beyond the pads (USB mouth, terminal wire entry)."""
    b, c = fp.body, fp.courtyard
    if b and c and max(b[0] - c[0], b[1] - c[1], c[2] - b[2], c[3] - b[3]) > 5.0:
        from hardforge.eda.kicad_pcb import rect_cover
        # area of the envelope beyond each body side; the antenna side has the most
        area = {"-x": 0.0, "-y": 0.0, "+x": 0.0, "+y": 0.0}
        for r in rect_cover(fp.courtyard_segments):
            w, h = r[2] - r[0], r[3] - r[1]
            area["-x"] += max(0.0, min(r[2], b[0]) - r[0]) * h
            area["+x"] += max(0.0, r[2] - max(r[0], b[2])) * h
            area["-y"] += max(0.0, min(r[3], b[1]) - r[1]) * w
            area["+y"] += max(0.0, r[3] - max(r[1], b[3])) * w
        d = max(area, key=area.get)
        return d, {"-x": b[0], "-y": b[1], "+x": b[2], "+y": b[3]}[d]
    b = b or c
    px0 = min(p.at[0] - p.size[0] / 2 for p in fp.pads)
    px1 = max(p.at[0] + p.size[0] / 2 for p in fp.pads)
    py0 = min(p.at[1] - p.size[1] / 2 for p in fp.pads)
    py1 = max(p.at[1] + p.size[1] / 2 for p in fp.pads)
    gaps = {"+y": b[3] - py1, "-y": py0 - b[1], "+x": b[2] - px1, "-x": px0 - b[0]}
    d = max(gaps, key=gaps.get)
    return d, {"-x": b[0], "-y": b[1], "+x": b[2], "+y": b[3]}[d]


def _edge_rot(out_dir: str, edge: str) -> int:
    """Rotation that makes local `out_dir` point at `edge`."""
    # rot_pt(1, 0, 90) = (0, -1): +x needs 270 to reach +y, -x needs 90
    to_plus_y = {"+y": 0, "-y": 180, "+x": 270, "-x": 90}[out_dir]
    return (to_plus_y + _ROT_FOR_PLUS_Y[edge]) % 360


def build_geometry(compiled, pin_net: dict, envelope_margin: float = 0.5, spec: Optional[dict] = None) -> list[Geo]:
    if spec is not None:
        er = [r for r in spec["rules"] if r.get("type") == "edge" and not r.get("_invalid")]
        edge_refs = {r["part"] for r in er}
        facing = {r["part"]: r.get("facing") for r in er}
        spec_side = {r["part"]: r.get("side") for r in er if r.get("side")}
    else:
        edge_refs = {h.data.get("part") for h in compiled.hints if h.rule == "edge"}
        facing = {h.data.get("part"): h.data.get("facing") for h in compiled.hints if h.rule == "edge"}
        spec_side = {}
    from hardforge.eda.kicad_pcb import rect_cover
    out = []
    intent = getattr(getattr(compiled.design, "board", None), "edges", {}) or {}
    for ref, pi in sorted(compiled.parts.items()):
        fp = load_footprint(pi.footprint)
        c, b = fp.courtyard, fp.body
        envelope = bool(c and b and max(b[0] - c[0], b[1] - c[1], c[2] - b[2], c[3] - b[3]) > 5.0)
        if envelope:
            rect = (b[0] - envelope_margin, b[1] - envelope_margin, b[2] + envelope_margin, b[3] + envelope_margin)
            keep = rect_cover(fp.courtyard_segments)
        elif c:
            rect, keep = c, []
        else:
            xs = [p.at[0] + s * p.size[0] / 2 for p in fp.pads for s in (-1, 1)]
            ys = [p.at[1] + s * p.size[1] / 2 for p in fp.pads for s in (-1, 1)]
            rect, keep = (min(xs) - .25, min(ys) - .25, max(xs) + .25, max(ys) + .25), []
        pads = []
        seen = set()
        for p in fp.pads:
            if p.kind == "np_thru_hole" or (p.number, round(p.at[0], 2), round(p.at[1], 2)) in seen:
                continue
            seen.add((p.number, round(p.at[0], 2), round(p.at[1], 2)))
            w, h = (p.size[1], p.size[0]) if round(p.at[2]) % 180 == 90 else p.size   # pad's own rotation
            pads.append((p.number, p.at[0], p.at[1], w, h, pin_net.get((ref, p.number), "")))
        g = Geo(ref, pi.instance, pi.footprint, rect, keep, pads, edge=ref in edge_refs)
        if envelope:
            # wings = keep-out rects wider/taller than the body; where they cross the body is the antenna
            for k in keep:
                if (k[2] - k[0]) > (b[2] - b[0]) + 5 or (k[3] - k[1]) > (b[3] - b[1]) + 5:
                    a = (max(k[0], b[0]), max(k[1], b[1]), min(k[2], b[2]), min(k[3], b[3]))
                    if a[2] > a[0] and a[3] > a[1]:
                        g.antenna.append(a)
        want = spec_side.get(ref) or intent.get(f"{pi.instance}.{pi.key}") or (
            intent.get(pi.instance) if ref in edge_refs else None)
        if want:
            if want not in EDGES:
                raise ValueError(f"board.edges.{pi.instance}: '{want}' is not one of {', '.join(EDGES)}")
            g.edge, g.fixed_edge = True, want
        if g.edge:
            g.out_dir, g.out_face = _out_dir(fp)
            if facing.get(ref) in ("+x", "-x", "+y", "-y"):
                g.out_dir = facing[ref]
                g.out_face = {"-x": rect[0], "-y": rect[1], "+x": rect[2], "+y": rect[3]}[g.out_dir]
        out.append(g)
    return out


# ---------------------------------------------------------------- rules
@dataclass
class Rule:
    kind: str                   # near | hot_loop | noisy | apart | relative | region
    parts: list[int]
    target: Optional[tuple[int, str]] = None      # (part index, pin number) for near
    max_mm: float = 0.0
    net: str = ""
    label: str = ""
    weight: float = 1.0
    source: str = ""
    extra: dict = field(default_factory=dict)     # apart: dmin; relative: dx, dy, tol; region: rect, hard


def build_rules(compiled, geos: list[Geo], notes: list[str], spec: Optional[dict] = None) -> list[Rule]:
    """Engine rules from the PlacementSpec (hardforge.place.spec); invalid rules are skipped."""
    from hardforge.place.spec import build_spec
    spec = spec or build_spec(compiled)
    idx = {g.ref: i for i, g in enumerate(geos)}
    rules = []
    for r in spec["rules"]:
        if r.get("_invalid"):
            continue
        t, src = r.get("type"), r.get("source", "")
        if t == "near":
            tg = r.get("target")
            if r.get("part") not in idx or not tg or tg.get("ref") not in idx:
                notes.append(f"{r.get('id')}: near {r.get('part')}→{tg} not resolvable, skipped")
                continue
            label = f"{r['part']}→{tg['ref']}{'.' + str(tg['pin']) if tg.get('pin') else ''} ≤{r['dmax']:g}mm"
            rules.append(Rule("near", [idx[r["part"]]], (idx[tg["ref"]], str(tg.get("pin") or "")),
                              float(r["dmax"]), label=label, weight=float(r.get("weight", 1.0)), source=src))
        elif t in ("hot_loop", "noisy"):
            ps = [idx[x] for x in r.get("parts", []) if x in idx]
            rules.append(Rule(t, ps, net=r.get("net", ""), label=f"{t} " + "/".join(r.get("parts", [])),
                              weight=float(r.get("weight", 1.0)), source=src))
        elif t == "apart":
            a, b = r["parts"]
            rules.append(Rule("apart", [idx[a], idx[b]], label=f"{a}↔{b} ≥{r['dmin']:g}mm",
                              weight=float(r.get("weight", 1.0)), source=src, extra={"dmin": float(r["dmin"])}))
        elif t == "relative":
            a, b = r["part"], r["target"]["ref"]
            dx, dy, tol = float(r.get("dx", 0)), float(r.get("dy", 0)), float(r.get("tol", 2.0))
            rules.append(Rule("relative", [idx[a]], (idx[b], ""), label=f"{a}−{b} = ({dx:g},{dy:g})±{tol:g}mm",
                              weight=float(r.get("weight", 1.0)), source=src, extra={"dx": dx, "dy": dy, "tol": tol}))
        elif t == "region":
            from hardforge.place.spec import region_rect
            rc = region_rect(r, spec.get("board", {}) or {})
            ps = [idx[x] for x in r.get("parts", []) if x in idx]
            if rc is None or not ps:
                notes.append(f"{r.get('id')}: region without a rect/board size, skipped")
                continue
            rules.append(Rule("region", ps, label=f"region {'/'.join(r['parts'])} in {[round(v, 1) for v in rc]}",
                              weight=float(r.get("weight", 1.0)), source=src,
                              extra={"rect": rc, "hard": bool(r.get("hard"))}))
    return rules


def _centre(a):
    return (a[0] + a[2]) / 2, (a[1] + a[3]) / 2


def _beyond(a, rc) -> float:
    """How far rect a sticks out of rect rc (mm, summed over sides)."""
    return max(0.0, rc[0] - a[0]) + max(0.0, a[2] - rc[2]) + max(0.0, rc[1] - a[1]) + max(0.0, a[3] - rc[3])


# ---------------------------------------------------------------- engine
@dataclass
class Result:
    x: list[float]
    y: list[float]
    r: list[int]
    edge: list[Optional[str]]
    cost: float
    legal: bool
    breakdown: dict = field(default_factory=dict)
    rule_report: list = field(default_factory=list)
    seed: int = 0


class Placer:
    W_NET, W_GND, W_PWR = 1.0, 0.15, 0.5
    W_OVL, W_OUT = 60.0, 60.0
    W_NEAR, W_LOOP, W_NOISY = 60.0, 1.0, 40.0
    GAP = 0.25            # courtyard-to-courtyard
    MARGIN = 0.5          # courtyard to board edge (non-edge parts)
    ANT_MM, MCU_MM = 10.0, 5.0
    HARD_MAX = 100.0
    EDGE_SIDE_EXTRA = 0.0   # extra lateral distance of edge parts from the corners

    def __init__(self, geos: list[Geo], rules: list[Rule], size: tuple[float, float],
                 gnd_nets=("GND",), power_nets=(), net_weights: Optional[dict] = None):
        self.g = geos
        self.rules = rules
        self.W, self.H = size
        self.n = len(geos)
        self.hard = 1.0            # overlap/outside weight multiplier, raised during annealing
        nets: dict[str, list[tuple[int, int]]] = {}
        for i, g in enumerate(geos):
            for k, p in enumerate(g.pads):
                if p[5] and not p[5].startswith("unconnected-"):
                    nets.setdefault(p[5], []).append((i, k))
        self.nets = {n: v for n, v in nets.items() if len({i for i, _ in v}) > 1}
        self.net_w = {n: (self.W_GND if n in gnd_nets or n.endswith("GND") else
                          self.W_PWR if n in power_nets or n.startswith("+") else self.W_NET) for n in self.nets}
        for n, w in (net_weights or {}).items():
            if n in self.net_w:
                self.net_w[n] = w
        self.part_nets = [sorted({n for n, v in self.nets.items() if any(i == j for j, _ in v)}) for i in range(self.n)]
        self.part_rules = [[k for k, r in enumerate(rules) if i in r.parts or (r.target and r.target[0] == i)]
                           for i in range(self.n)]
        self.env = [i for i, g in enumerate(geos) if g.keepouts]
        self.noisy_parts = {i for r in rules if r.kind == "noisy" for i in r.parts}
        # per-rotation local geometry caches
        self._rect = [{r: rot_rect(g.rect, r) for r in (0, 90, 180, 270)} for g in geos]
        self._keep = [{r: [rot_rect(k, r) for k in g.keepouts] for r in (0, 90, 180, 270)} for g in geos]
        self._ant = [{r: [rot_rect(k, r) for k in g.antenna] for r in (0, 90, 180, 270)} for g in geos]
        self._pads = [{r: [rot_pt(p[1], p[2], r) for p in g.pads] for r in (0, 90, 180, 270)} for g in geos]
        self._padsz = [{r: [(p[3], p[4]) if r in (0, 180) else (p[4], p[3]) for p in g.pads] for r in (0, 90, 180, 270)}
                       for g in geos]

    # ---- geometry in board coordinates
    def rect(self, i, s):
        x, y, r = s[0][i], s[1][i], s[2][i]
        a = self._rect[i][r]
        return (x + a[0], y + a[1], x + a[2], y + a[3])

    def keeps(self, i, s):
        x, y, r = s[0][i], s[1][i], s[2][i]
        return [(x + a[0], y + a[1], x + a[2], y + a[3]) for a in self._keep[i][r]]

    def antennas(self, i, s):
        x, y, r = s[0][i], s[1][i], s[2][i]
        return [(x + a[0], y + a[1], x + a[2], y + a[3]) for a in self._ant[i][r]]

    def pad_xy(self, i, k, s):
        x, y, r = s[0][i], s[1][i], s[2][i]
        p = self._pads[i][r][k]
        return x + p[0], y + p[1]

    def pad_rect(self, i, k, s):
        cx, cy = self.pad_xy(i, k, s)
        w, h = self._padsz[i][s[2][i]][k]
        return (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)

    # ---- edge parts
    def edge_pose(self, i, edge: str, t: float):
        """Origin + rotation of edge part i flush with `edge`, at position t along it."""
        g = self.g[i]
        r = _edge_rot(g.out_dir, edge)
        face = {"+y": (0, g.out_face), "-y": (0, g.out_face), "+x": (g.out_face, 0), "-x": (g.out_face, 0)}[g.out_dir]
        fx, fy = rot_pt(face[0], face[1], r)          # outward face point, relative to origin
        a = self._rect[i][r]
        if edge in ("top", "bottom"):
            ey = 0.0 if edge == "top" else self.H
            m = self.MARGIN + self.EDGE_SIDE_EXTRA
            lo, hi = -a[0] + m, self.W - a[2] - m
            x = min(max(t, lo), hi) if lo <= hi else (lo + hi) / 2
            return x, ey - fy, r
        ex = 0.0 if edge == "left" else self.W
        m = self.MARGIN + self.EDGE_SIDE_EXTRA
        lo, hi = -a[1] + m, self.H - a[3] - m
        y = min(max(t, lo), hi) if lo <= hi else (lo + hi) / 2
        return ex - fx, y, r

    # ---- cost
    def net_cost(self, n, s):
        xs, ys = [], []
        for i, k in self.nets[n]:
            px, py = self.pad_xy(i, k, s)
            xs.append(px)
            ys.append(py)
        return self.net_w[n] * ((max(xs) - min(xs)) + (max(ys) - min(ys)))

    def pair_cost(self, i, j, s):
        a, b = self.rect(i, s), self.rect(j, s)
        c = _overlap(a, b, self.GAP)
        if self.g[j].keepouts:
            c += sum(_overlap(a, k) for k in self.keeps(j, s))
        if self.g[i].keepouts:
            c += sum(_overlap(b, k) for k in self.keeps(i, s))
        return self.W_OVL * self.hard * c

    def pairs_of(self, i, s, skip=()) -> float:
        """Sum of pair_cost(i, j) over all j (fast path: rect of i computed once, inline test)."""
        x, y, r = s[0][i], s[1][i], s[2][i]
        a = self._rect[i][r]
        ax0, ay0, ax1, ay1 = x + a[0], y + a[1], x + a[2], y + a[3]
        g = self.GAP
        xs, ys, rs = s[0], s[1], s[2]
        c = 0.0
        for j in range(self.n):
            if j == i or j in skip:
                continue
            b = self._rect[j][rs[j]]
            bx, by = xs[j], ys[j]
            w = min(ax1, bx + b[2]) - max(ax0, bx + b[0]) + g
            if w > 0:
                h = min(ay1, by + b[3]) - max(ay0, by + b[1]) + g
                if h > 0:
                    c += w * h
        ri = (ax0, ay0, ax1, ay1)
        for e in self.env:
            if e == i or e in skip:
                if e == i:
                    for k in self.keeps(i, s):
                        for j in range(self.n):
                            if j != i and j not in skip:
                                c += _overlap(self.rect(j, s), k)
                continue
            for k in self.keeps(e, s):
                c += _overlap(ri, k)
        return self.W_OVL * self.hard * c

    def self_cost(self, i, s):
        if self.g[i].edge:
            return 0.0
        return self.W_OUT * self.hard * _outside(self.rect(i, s), self.W, self.H, self.MARGIN)

    def near_dist(self, r: Rule, s) -> float:
        """Pad-edge to pad-edge distance between the part's pad on the target's net and the
        target pin (or courtyard to courtyard when the target is a whole part)."""
        i = r.parts[0]
        ti, pin = r.target
        if not pin:
            return rect_dist(self.rect(i, s), self.rect(ti, s))
        tk = [k2 for k2, p in enumerate(self.g[ti].pads) if p[0] == pin]
        trs = [self.pad_rect(ti, k2, s) for k2 in tk] or [self.rect(ti, s)]
        tnet = self.g[ti].pads[tk[0]][5] if tk else ""
        mine = [k2 for k2, p in enumerate(self.g[i].pads) if tnet and p[5] == tnet] or range(len(self.g[i].pads))
        return min(rect_dist(self.pad_rect(i, k2, s), tr) for k2 in mine for tr in trs)

    ACCESS_MM = 3.5

    def pin_access(self, r: Rule, s) -> float:
        """A pin that must get a part next to it (decoupling) needs room on its outer side:
        shortfall (mm) of the space between that pad and the board edge, for edge parts."""
        ti, pin = r.target
        if not pin or not self.g[ti].edge:
            return 0.0
        k = next((k for k, p in enumerate(self.g[ti].pads) if p[0] == pin), None)
        if k is None:
            return 0.0
        a = self.rect(ti, s)
        pr = self.pad_rect(ti, k, s)
        cx, cy = (pr[0] + pr[2]) / 2, (pr[1] + pr[3]) / 2
        # pin side = the part side nearest to the pad
        side = min((cx - a[0], "l"), (a[2] - cx, "r"), (cy - a[1], "t"), (a[3] - cy, "b"))[1]
        room = {"l": a[0], "r": self.W - a[2], "t": a[1], "b": self.H - a[3]}[side]
        return max(0.0, self.ACCESS_MM - room)

    def rule_cost(self, k, s):
        r = self.rules[k]
        if r.kind == "near":
            d = self.near_dist(r, s)
            ex = max(0.0, d - r.max_mm) + self.pin_access(r, s)
            return r.weight * (self.W_NEAR * ex + 0.3 * d)
        if r.kind == "hot_loop":
            cs = [self.rect(i, s) for i in r.parts]
            xs = [(c[0] + c[2]) / 2 for c in cs]
            ys = [(c[1] + c[3]) / 2 for c in cs]
            return self.W_LOOP * 2 * ((max(xs) - min(xs)) + (max(ys) - min(ys)))
        if r.kind == "noisy":
            c = 0.0
            for i in r.parts:
                a = self.rect(i, s)
                for e in self.env:
                    c += max(0.0, self.MCU_MM - rect_dist(a, self.rect(e, s)))
                    for k in self.antennas(e, s):
                        c += max(0.0, self.ANT_MM - rect_dist(a, k))
            return self.W_NOISY * c
        if r.kind == "apart":
            d = rect_dist(self.rect(r.parts[0], s), self.rect(r.parts[1], s))
            return r.weight * self.W_NEAR * max(0.0, r.extra["dmin"] - d)
        if r.kind == "relative":
            return r.weight * self.W_NEAR * 0.5 * max(0.0, self.rel_err(r, s) - r.extra["tol"])
        if r.kind == "region":
            over = sum(_beyond(self.rect(i, s), r.extra["rect"]) for i in r.parts)
            return (self.W_OUT * self.hard if r.extra["hard"] else r.weight * self.W_NEAR * 0.5) * over
        return 0.0

    def rel_err(self, r: Rule, s) -> float:
        ax, ay = _centre(self.rect(r.parts[0], s))
        bx, by = _centre(self.rect(r.target[0], s))
        return math.hypot(ax - bx - r.extra["dx"], ay - by - r.extra["dy"])

    def total(self, s) -> float:
        c = sum(self.net_cost(n, s) for n in self.nets)
        c += sum(self.pair_cost(i, j, s) for i in range(self.n) for j in range(i + 1, self.n))
        c += sum(self.self_cost(i, s) for i in range(self.n))
        c += sum(self.rule_cost(k, s) for k in range(len(self.rules)))
        return c

    def local(self, i, s, others=None) -> float:
        """Cost terms that change when part i moves."""
        c = sum(self.net_cost(n, s) for n in self.part_nets[i])
        c += self.pairs_of(i, s)
        c += self.self_cost(i, s)
        c += sum(self.rule_cost(k, s) for k in self.part_rules[i])
        return c

    def local2(self, i, j, s) -> float:
        nets = set(self.part_nets[i]) | set(self.part_nets[j])
        rules = set(self.part_rules[i]) | set(self.part_rules[j])
        c = sum(self.net_cost(n, s) for n in nets)
        c += self.pairs_of(i, s)
        c += self.pairs_of(j, s, skip=(i,))
        c += self.self_cost(i, s) + self.self_cost(j, s)
        c += sum(self.rule_cost(k, s) for k in rules)
        return c

    def violations(self, s) -> dict:
        k = self.W_OVL * self.hard
        ovl = sum(self.pair_cost(i, j, s) for i in range(self.n) for j in range(i + 1, self.n)) / k
        out = sum(self.self_cost(i, s) for i in range(self.n)) / (self.W_OUT * self.hard)
        return {"overlap_mm2": round(ovl, 3), "outside_mm2": round(out, 3)}

    # ---- search
    def initial(self, rng) -> tuple:
        xs, ys, rs, es, ts = [0.0] * self.n, [0.0] * self.n, [0] * self.n, [None] * self.n, [0.0] * self.n
        for i, g in enumerate(self.g):
            if g.edge:
                es[i] = g.fixed_edge or rng.choice(EDGES)
                ts[i] = rng.uniform(0, max(self.W, self.H))
                xs[i], ys[i], rs[i] = self.edge_pose(i, es[i], ts[i])
            else:
                xs[i], ys[i] = rng.uniform(5, self.W - 5), rng.uniform(5, self.H - 5)
                rs[i] = rng.choice((0, 90, 180, 270))
        return [xs, ys, rs, es, ts]

    def anneal(self, seed: int = 1, iters: int = 60000, init=None) -> Result:
        rng = random.Random(seed)
        self.hard = 0.2
        s = init or self.initial(rng)
        cost = self.total(s)
        stages = 8
        free = [i for i in range(self.n) if not self.g[i].edge]
        edge = [i for i in range(self.n) if self.g[i].edge]
        # temperature from typical uphill moves
        T0 = max(5.0, cost / self.n * 0.5)
        Tend = 0.02
        span = max(self.W, self.H)
        best = (cost, [list(v) for v in s])
        for it in range(iters):
            if it % (iters // stages) == 0 and it:
                # penalty continuation: soft overlaps early (parts can pass each other), hard late
                self.hard = min(self.HARD_MAX, self.hard * 2.3)
                cost = self.total(s)
                best = (cost, [list(v) for v in s])
            T = T0 * (Tend / T0) ** (it / iters)
            frac = T / T0
            u = rng.random()
            if edge and u < 0.12:
                i = rng.choice(edge)
                old = (s[0][i], s[1][i], s[2][i], s[3][i], s[4][i])
                before = self.local(i, s)
                if rng.random() < 0.15:
                    s[3][i] = self.g[i].fixed_edge or rng.choice(EDGES)
                    s[4][i] = rng.uniform(0, span)
                else:
                    s[4][i] += rng.gauss(0, max(0.5, span * 0.3 * frac))
                s[0][i], s[1][i], s[2][i] = self.edge_pose(i, s[3][i], s[4][i])
                d = self.local(i, s) - before
                if d <= 0 or rng.random() < math.exp(-d / T):
                    cost += d
                else:
                    s[0][i], s[1][i], s[2][i], s[3][i], s[4][i] = old
            elif u < 0.22 and len(free) > 1:
                i, j = rng.sample(free, 2)
                before = self.local2(i, j, s)
                s[0][i], s[0][j] = s[0][j], s[0][i]
                s[1][i], s[1][j] = s[1][j], s[1][i]
                d = self.local2(i, j, s) - before
                if d <= 0 or rng.random() < math.exp(-d / T):
                    cost += d
                else:
                    s[0][i], s[0][j] = s[0][j], s[0][i]
                    s[1][i], s[1][j] = s[1][j], s[1][i]
            else:
                i = rng.choice(free)
                old = (s[0][i], s[1][i], s[2][i])
                before = self.local(i, s)
                if rng.random() < 0.12:
                    s[2][i] = rng.choice((0, 90, 180, 270))
                else:
                    sig = max(0.3, span * 0.35 * frac)
                    s[0][i] = min(max(s[0][i] + rng.gauss(0, sig), -2), self.W + 2)
                    s[1][i] = min(max(s[1][i] + rng.gauss(0, sig), -2), self.H + 2)
                d = self.local(i, s) - before
                if d <= 0 or rng.random() < math.exp(-d / T):
                    cost += d
                else:
                    s[0][i], s[1][i], s[2][i] = old
            if cost < best[0] - 1e-9:
                best = (cost, [list(v) for v in s])
        s = best[1]
        self.hard = self.HARD_MAX
        self.legalise(s)
        for _ in range(2):
            self.repair(s)
            self.refine(s, rng)
        return self.result(s, seed)

    def _bad(self, i, s) -> float:
        return self.pairs_of(i, s) + self.self_cost(i, s)

    def legalise(self, s, step: float = 0.25, radius: float = 30.0) -> None:
        """Move overlapping/outside parts to the cheapest legal spot nearby (spiral search),
        smallest parts first so big parts keep their annealed spots."""
        edge = [i for i in range(self.n) if self.g[i].edge]

        def edge_bad(i):
            return sum(self.pair_cost(i, j, s) for j in edge if j != i)

        # 1) edge parts: legal against each other (free parts will be moved out of the way)
        for i in edge:
            if edge_bad(i) <= 1e-9:
                continue
            best = None
            for e in ((self.g[i].fixed_edge,) if self.g[i].fixed_edge else EDGES):
                for t in [k * 0.5 for k in range(int(max(self.W, self.H) * 2) + 1)]:
                    s[0][i], s[1][i], s[2][i] = self.edge_pose(i, e, t)
                    if edge_bad(i) <= 1e-9:
                        c = self.local(i, s)
                        if best is None or c < best[0]:
                            best = (c, e, t)
            if best:
                s[3][i], s[4][i] = best[1], best[2]
            s[0][i], s[1][i], s[2][i] = self.edge_pose(i, s[3][i], s[4][i])
        # 2) free parts, smallest first so big parts keep their annealed spots
        order = sorted((i for i in range(self.n) if not self.g[i].edge),
                       key=lambda i: (self.g[i].rect[2] - self.g[i].rect[0]) * (self.g[i].rect[3] - self.g[i].rect[1]))
        for _ in range(3):
            moved = False
            for i in order:
                if self._bad(i, s) <= 1e-9:
                    continue
                moved = True
                x0, y0, r0 = s[0][i], s[1][i], s[2][i]
                best = None
                ring = 0
                while best is None and ring * step <= radius:
                    ring += 1
                    for dx in range(-ring, ring + 1):
                        for dy in (-ring, ring) if abs(dx) != ring else range(-ring, ring + 1):
                            for r in (r0, (r0 + 90) % 360, (r0 + 180) % 360, (r0 + 270) % 360):
                                s[0][i], s[1][i], s[2][i] = x0 + dx * step, y0 + dy * step, r
                                if self._bad(i, s) <= 1e-9:
                                    c = self.local(i, s)
                                    if best is None or c < best[0]:
                                        best = (c, s[0][i], s[1][i], r)
                if best:
                    s[0][i], s[1][i], s[2][i] = best[1], best[2], best[3]
                else:
                    s[0][i], s[1][i], s[2][i] = x0, y0, r0
            if not moved:
                break

    def repair(self, s, step: float = 0.25, radius: float = 8.0) -> None:
        """Rule repair after legalisation: a part that misses its `near` target is searched
        for a legal spot around the target pin; failing that, swapped with a similar-sized
        part near the target. Accepts only legal, cheaper states."""
        for r in self.rules:
            if r.kind != "near" or self.near_dist(r, s) <= r.max_mm + 1e-6:
                continue
            i, (ti, pin) = r.parts[0], r.target
            if self.g[i].edge:
                continue
            if pin:
                k = next((k for k, p in enumerate(self.g[ti].pads) if p[0] == pin), None)
                cx, cy = self.pad_xy(ti, k, s) if k is not None else self.pad_xy(ti, 0, s)
            else:
                a = self.rect(ti, s)
                cx, cy = (a[0] + a[2]) / 2, (a[1] + a[3]) / 2
            x0, y0, r0 = s[0][i], s[1][i], s[2][i]
            cur = self.local(i, s)
            best = None
            n = int(radius / step)
            for dx in range(-n, n + 1):
                for dy in range(-n, n + 1):
                    for rr in (0, 90, 180, 270):
                        s[0][i], s[1][i], s[2][i] = cx + dx * step, cy + dy * step, rr
                        if self._bad(i, s) <= 1e-9:
                            c = self.local(i, s)
                            if c < cur - 1e-6 and (best is None or c < best[0]):
                                best = (c, s[0][i], s[1][i], rr)
            if best:
                s[0][i], s[1][i], s[2][i] = best[1], best[2], best[3]
                continue
            s[0][i], s[1][i], s[2][i] = x0, y0, r0
            # swap with a free part of similar size whose centre is near the target
            ai = (self.g[i].rect[2] - self.g[i].rect[0]) * (self.g[i].rect[3] - self.g[i].rect[1])
            cands = []
            for j in range(self.n):
                if j in (i, ti) or self.g[j].edge:
                    continue
                aj = (self.g[j].rect[2] - self.g[j].rect[0]) * (self.g[j].rect[3] - self.g[j].rect[1])
                if 0.5 <= aj / ai <= 2.0:
                    b = self.rect(j, s)
                    cands.append((math.hypot((b[0] + b[2]) / 2 - cx, (b[1] + b[3]) / 2 - cy), j))
            for _, j in sorted(cands)[:6]:
                before = self.local2(i, j, s)
                xi, yi, ri, xj, yj, rj = s[0][i], s[1][i], s[2][i], s[0][j], s[1][j], s[2][j]
                done = False
                for ra in (ri, (ri + 90) % 360):
                    for rb in (rj, (rj + 90) % 360):
                        s[0][i], s[1][i], s[2][i] = xj, yj, ra
                        s[0][j], s[1][j], s[2][j] = xi, yi, rb
                        if self._bad(i, s) <= 1e-9 and self._bad(j, s) <= 1e-9 and self.local2(i, j, s) < before - 1e-6:
                            done = True
                            break
                    if done:
                        break
                if done:
                    break
                s[0][i], s[1][i], s[2][i], s[0][j], s[1][j], s[2][j] = xi, yi, ri, xj, yj, rj

    def refine(self, s, rng, passes: int = 3, step: float = 0.25) -> None:
        """Greedy legal-only polishing: small moves/rotations that lower the cost."""
        for _ in range(passes):
            improved = False
            for i in range(self.n):
                if self.g[i].edge:
                    continue
                if self._bad(i, s) > 1e-9:
                    continue
                cur = self.local(i, s)
                x0, y0, r0 = s[0][i], s[1][i], s[2][i]
                best = (cur, x0, y0, r0)
                for dx, dy in ((step, 0), (-step, 0), (0, step), (0, -step), (2 * step, 0), (-2 * step, 0),
                               (0, 2 * step), (0, -2 * step)):
                    for r in (r0, (r0 + 90) % 360, (r0 + 270) % 360, (r0 + 180) % 360):
                        s[0][i], s[1][i], s[2][i] = x0 + dx, y0 + dy, r
                        if self._bad(i, s) <= 1e-9:
                            c = self.local(i, s)
                            if c < best[0] - 1e-6:
                                best = (c, s[0][i], s[1][i], r)
                s[0][i], s[1][i], s[2][i] = best[1], best[2], best[3]
                improved |= best[0] < cur - 1e-6
            if not improved:
                break

    def rule_report(self, s) -> list[dict]:
        out = []
        for k, r in enumerate(self.rules):
            if r.kind == "near":
                d = self.near_dist(r, s)
                out.append({"rule": "near", "label": r.label, "value_mm": round(d, 2), "limit_mm": r.max_mm,
                            "ok": d <= r.max_mm + 1e-6})
            elif r.kind == "noisy":
                worst_ant = min((rect_dist(self.rect(i, s), k) for i in r.parts for e in self.env
                                 for k in self.antennas(e, s)), default=99)
                worst_mcu = min((rect_dist(self.rect(i, s), self.rect(e, s)) for i in r.parts for e in self.env),
                                default=99)
                out.append({"rule": "noisy", "label": r.label, "antenna_mm": round(worst_ant, 2),
                            "mcu_mm": round(worst_mcu, 2),
                            "ok": worst_ant >= self.ANT_MM - 1e-6 and worst_mcu >= self.MCU_MM - 1e-6})
            elif r.kind == "hot_loop":
                cs = [self.rect(i, s) for i in r.parts]
                span = max(c[2] for c in cs) - min(c[0] for c in cs) + max(c[3] for c in cs) - min(c[1] for c in cs)
                out.append({"rule": "hot_loop", "label": r.label, "span_mm": round(span, 2), "ok": True})
            elif r.kind == "apart":
                d = rect_dist(self.rect(r.parts[0], s), self.rect(r.parts[1], s))
                out.append({"rule": "apart", "label": r.label, "value_mm": round(d, 2), "min_mm": r.extra["dmin"],
                            "ok": d >= r.extra["dmin"] - 1e-6})
            elif r.kind == "relative":
                e = self.rel_err(r, s)
                out.append({"rule": "relative", "label": r.label, "error_mm": round(e, 2), "tol_mm": r.extra["tol"],
                            "ok": e <= r.extra["tol"] + 1e-6})
            elif r.kind == "region":
                over = max(_beyond(self.rect(i, s), r.extra["rect"]) for i in r.parts)
                out.append({"rule": "region", "label": r.label, "outside_mm": round(over, 2),
                            "hard": r.extra["hard"], "ok": over <= 1e-6})
        return out

    def result(self, s, seed) -> Result:
        v = self.violations(s)
        legal = v["overlap_mm2"] <= 1e-6 and v["outside_mm2"] <= 1e-6
        wl = sum(self.net_cost(n, s) / self.net_w[n] for n in self.nets if self.net_w[n] == self.W_NET)
        return Result(list(s[0]), list(s[1]), list(s[2]), list(s[3]), self.total(s), legal,
                      {**v, "signal_hpwl_mm": round(wl, 1)}, self.rule_report(s), seed)


def place(compiled, pin_net: dict, size: tuple[float, float], seeds=(1, 2, 3), iters: int = 60000,
          notes: Optional[list] = None, spec: Optional[dict] = None) -> tuple[list[Geo], Result]:
    """pin_net uses the board's net names; spec nets use the compiler's names, so net
    weights are mapped through the pins they share."""
    from hardforge.place.spec import build_spec
    notes = notes if notes is not None else []
    spec = spec or build_spec(compiled, size)
    geos = build_geometry(compiled, pin_net, spec=spec)
    rules = build_rules(compiled, geos, notes, spec)
    own = {(pr.ref, pr.pin): n for n, net in compiled.board.nets.items() for pr in net.nodes}
    rename = {own[k]: v for k, v in pin_net.items() if k in own}
    weights = {rename.get(n["name"], n["name"]): n["weight"] for n in spec.get("nets", [])
               if n["weight"] not in (1.0,) and not n.get("plane")}
    pl = Placer(geos, rules, size, net_weights=weights)
    if len(seeds) > 1:
        import concurrent.futures as cf
        import os
        with cf.ProcessPoolExecutor(max_workers=min(len(seeds), os.cpu_count() or 1)) as ex:
            results = list(ex.map(_anneal_job, [(pl, sd, iters) for sd in seeds]))
    else:
        results = [pl.anneal(seeds[0], iters)]
    best = min(results, key=lambda r: (not r.legal, sum(not x["ok"] for x in r.rule_report), r.cost))
    return geos, best


def _anneal_job(args):
    pl, sd, iters = args
    return pl.anneal(sd, iters)
