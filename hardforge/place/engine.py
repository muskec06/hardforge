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
    halo: list = field(default_factory=list)      # local rects no other part may enter (high-voltage pad clearance)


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


def build_geometry(compiled, pin_net: dict, envelope_margin: float = 0.75, spec: Optional[dict] = None) -> list[Geo]:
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
    hv = _hv_pads(compiled)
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
            # a keep-out zone reaching past the courtyard (MDBT50Q antenna: ±6.2 vs ±5.75 mm) belongs to the part
            rect = (min([c[0]] + [k[0] for k in fp.keepouts]), min([c[1]] + [k[1] for k in fp.keepouts]),
                    max([c[2]] + [k[2] for k in fp.keepouts]), max([c[3]] + [k[3] for k in fp.keepouts]))
            keep = []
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
        # relay contacts / mains terminals: routing and DRC hold their net class clearance from all other
        # copper, so no other part may sit inside it (it is not part of the rect: edge parts stay at the edge)
        g.halo = [(x - w / 2 - c, y - h / 2 - c, x + w / 2 + c, y + h / 2 + c)
                  for num, x, y, w, h, _ in pads if (c := hv.get((ref, num)))]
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


def _hv_pads(compiled) -> dict[tuple[str, str], float]:
    """{(ref, pad number): clearance mm} for the pins a block marks high_voltage."""
    lib, out = default_library(), {}
    for h in getattr(compiled, "hints", []):
        if h.rule != "high_voltage":
            continue
        clr = float(h.data.get("clearance_mm", 3.0))
        for item in h.data.get("parts", []):
            ref, _, pin = str(item).partition(".")
            if ref not in compiled.parts or not pin:
                continue
            pd = lib.part(compiled.parts[ref].part).pin(pin)
            key = (ref, pd.number if pd else pin)
            out[key] = max(out.get(key, 0.0), clr)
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
                              float(r["dmax"]), label=label + (" facing" if r.get("facing") else ""),
                              weight=float(r.get("weight", 1.0)), source=src,
                              extra={"facing": True} if r.get("facing") else {}))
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
        elif t == "fixed":
            if r.get("part") not in idx:
                continue
            rules.append(Rule("fixed", [idx[r["part"]]], label=f"{r['part']} at {r.get('corner')} +{r.get('inset')}mm",
                              source=src, extra={"corner": r.get("corner", "tl"), "inset": float(r.get("inset", 4.0))}))
        elif t == "height":
            from hardforge.place.spec import region_rect
            rc = region_rect(r, spec.get("board", {}) or {})
            ps = [idx[x] for x in r.get("parts", []) if x in idx]
            if rc is None or not ps:
                continue
            rules.append(Rule("exclude", ps, label=f"≤{r['max_mm']:g} mm zone {[round(v, 1) for v in rc]}",
                              weight=float(r.get("weight", 1.0)), source=src,
                              extra={"rect": rc, "hard": bool(r.get("hard")), "max_mm": float(r["max_mm"])}))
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
    set_facing_guards(rules)
    return rules


def set_facing_guards(rules: list[Rule]) -> None:
    """A facing part (crystal) keeps the strip between it and the target pin free of the target's other
    satellites (the NRST capacitor next to the oscillator pins): those parts become the rule's guards."""
    for r in rules:
        if r.kind == "near" and r.extra.get("facing"):
            r.extra["guards"] = sorted({q.parts[0] for q in rules if q.kind == "near" and q is not r and q.target
                                        and q.target[0] == r.target[0] and q.parts[0] != r.parts[0]})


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
    W_RETURN = 0.0       # per mm of gap at each pad of a switching-loop capacitor: only tighten_loops sets it
    W_RETURN_TIGHT = 10.0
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
        self.part_rules = [[k for k, r in enumerate(rules) if i in r.parts or (r.target and r.target[0] == i)
                            or i in r.extra.get("guards", ())] for i in range(self.n)]
        self.env = [i for i, g in enumerate(geos) if g.keepouts or g.halo]    # parts with keep-out rects
        self.radio = [i for i, g in enumerate(geos) if g.keepouts]           # envelope parts (radio modules)
        self.clusters, self.cluster_of = {}, {}
        # mechanical parts pinned by a `fixed` rule (mounting holes): corner + inset, never moved
        self.pinned: dict[int, tuple[float, float, int]] = {}
        for r in rules:
            if r.kind == "fixed":
                c, ins = str(r.extra["corner"]), r.extra["inset"]
                self.pinned[r.parts[0]] = (ins if "l" in c else self.W - ins, ins if "t" in c else self.H - ins, 0)
        self.fixed: set[int] = set(self.pinned)   # parts that keep their position (pinned, incremental placement)
        self.noisy_parts = {i for r in rules if r.kind == "noisy" for i in r.parts}
        # per-rotation local geometry caches
        self._rect = [{r: rot_rect(g.rect, r) for r in (0, 90, 180, 270)} for g in geos]
        self._keep = [{r: [rot_rect(k, r) for k in g.keepouts + g.halo] for r in (0, 90, 180, 270)} for g in geos]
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
        if self._keep[j][0]:
            c += sum(_overlap(a, k) for k in self.keeps(j, s))
        if self._keep[i][0]:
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
    FACING_GAP = 0.3     # mm around the facing strip that other satellites of the target keep clear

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

    def facing_err(self, r: Rule, s) -> float:
        """`facing` near rule (a crystal on its oscillator pins): the part sits outside the target's body on
        the side of the target pin and in line with it, so the pin's track leaves straight out and no
        neighbouring pin's track runs between them. Error in mm: how far the part is inside the body
        line, plus how far its span along that side misses the pin, plus any guard part (another satellite
        of the target) inside the strip between pin and part, plus the part turned with its short side along
        the target's edge, plus diagonal pads in the wrong order (facing_order)."""
        ti, pin = r.target
        k = next((k for k, p in enumerate(self.g[ti].pads) if p[0] == pin), None)
        if k is None:
            return 0.0
        a, b = self.rect(ti, s), self.rect(r.parts[0], s)
        pr = self.pad_rect(ti, k, s)
        cx, cy = (pr[0] + pr[2]) / 2, (pr[1] + pr[3]) / 2
        side = min((cx - a[0], "l"), (a[2] - cx, "r"), (cy - a[1], "t"), (a[3] - cy, "b"))[1]
        out = {"l": max(0.0, b[2] - a[0]), "r": max(0.0, a[2] - b[0]),
               "t": max(0.0, b[3] - a[1]), "b": max(0.0, a[3] - b[1])}[side]
        if side in "lr":
            miss = max(0.0, b[1] - cy, cy - b[3])
            x0, x1 = (b[2], a[0]) if side == "l" else (a[2], b[0])
            corr = (x0 - self.FACING_GAP, min(b[1], cy) - self.FACING_GAP, x1 + self.FACING_GAP,
                    max(b[3], cy) + self.FACING_GAP)
        else:
            miss = max(0.0, b[0] - cx, cx - b[2])
            y0, y1 = (b[3], a[1]) if side == "t" else (a[3], b[1])
            corr = (min(b[0], cx) - self.FACING_GAP, y0 - self.FACING_GAP, max(b[2], cx) + self.FACING_GAP,
                    y1 + self.FACING_GAP)
        block = 0.0                            # guards inside the strip between the pin and the part
        for j in r.extra.get("guards", ()):
            c = self.rect(j, s)
            w, h = min(c[2], corr[2]) - max(c[0], corr[0]), min(c[3], corr[3]) - max(c[1], corr[1])
            if w > 0 and h > 0:
                block += min(w, h) + 0.5
        bw, bh = b[2] - b[0], b[3] - b[1]           # the long side along the target's edge: the wider pad gap
        turn = max(0.0, (bw - bh) if side in "lr" else (bh - bw))       # faces the pin (crystal stub, pcbops)
        return out + miss + block + turn + self.facing_order(r, s, side)

    def facing_order(self, r: Rule, s, side: str) -> float:
        """Diagonal signal pads (4-pad crystal): the far pad's stub leaves through the middle of the near
        pads (pcbops.crystal_stubs), so the near pad must sit on the same side as its own pin along the
        target's edge, or the two tracks cross (1.0); plus how far the centre line, where the stub leaves,
        misses the far pad's pin (mm)."""
        ti, pi = r.target[0], r.parts[0]
        from hardforge.place.spec import is_ground
        tp = {p[5]: k for k, p in enumerate(self.g[ti].pads) if p[5] and not is_ground(p[5])}
        mine = [(k, p[5]) for k, p in enumerate(self.g[pi].pads) if p[5] in tp]
        if len(mine) != 2 or mine[0][1] == mine[1][1]:
            return 0.0
        u, v = (0, 1) if side in "lr" else (1, 0)
        a = self.rect(ti, s)
        face = {"l": a[0], "r": a[2], "t": a[1], "b": a[3]}[side]
        (ka, na), (kb, nb) = mine
        pa, pb = self.pad_xy(pi, ka, s), self.pad_xy(pi, kb, s)
        if abs(pa[u] - pb[u]) < 0.3 or abs(pa[v] - pb[v]) < 0.3:     # not diagonal
            return 0.0
        (kn, nn, pn), (kf, nf, pf) = sorted([(ka, na, pa), (kb, nb, pb)], key=lambda x: abs(x[2][u] - face))
        b = self.rect(pi, s)
        mid = (b[v] + b[v + 2]) / 2
        i_n, i_f = self.pad_xy(ti, tp[nn], s), self.pad_xy(ti, tp[nf], s)
        cross = 1.0 if (i_n[v] - i_f[v]) * (pn[v] - mid) < 0 else 0.0
        return cross + abs(mid - i_f[v])                # the stub leaves on the centre line: aim it at its pin

    def rule_cost(self, k, s):
        r = self.rules[k]
        if r.kind == "near":
            d = self.near_dist(r, s)
            ex = max(0.0, d - r.max_mm) + self.pin_access(r, s)
            if r.extra.get("facing"):
                ex += self.facing_err(r, s)
            return r.weight * (self.W_NEAR * ex + 0.3 * d)
        if r.kind == "hot_loop":
            cs = [self.rect(i, s) for i in r.parts]
            xs = [(c[0] + c[2]) / 2 for c in cs]
            ys = [(c[1] + c[3]) / 2 for c in cs]
            return self.W_LOOP * 2 * ((max(xs) - min(xs)) + (max(ys) - min(ys))) + \
                self.W_RETURN * sum(g for _, _, gaps in self.loop_gaps(r, s) for g in gaps)
        if r.kind == "noisy":
            c = 0.0
            for i in r.parts:
                a = self.rect(i, s)
                for e in self.radio:
                    c += max(0.0, self.MCU_MM - rect_dist(a, self.rect(e, s)))
                    for k in self.antennas(e, s):
                        c += max(0.0, self.ANT_MM - rect_dist(a, k))
            return self.W_NOISY * c
        if r.kind == "apart":
            d = rect_dist(self.rect(r.parts[0], s), self.rect(r.parts[1], s))
            return r.weight * self.W_NEAR * max(0.0, r.extra["dmin"] - d)
        if r.kind == "relative":
            return r.weight * self.W_NEAR * 0.5 * max(0.0, self.rel_err(r, s) - r.extra["tol"])
        if r.kind == "exclude":
            over = sum(_overlap(self.rect(i, s), r.extra["rect"]) for i in r.parts)
            return (self.W_OUT * self.hard if r.extra["hard"] else r.weight * self.W_NEAR * 0.5) * over
        if r.kind == "region":
            over = sum(_beyond(self.rect(i, s), r.extra["rect"]) for i in r.parts)
            return (self.W_OUT * self.hard if r.extra["hard"] else r.weight * self.W_NEAR * 0.5) * over
        return 0.0

    def loop_gaps(self, r: Rule, s) -> list[tuple[int, int, list[float]]]:
        """(capacitor, IC, [gap mm per capacitor pad]) of a switching loop: pad edge to the nearest IC pad on the
        same net. The current goes out through one pad and back through the other, so both gaps count: a capacitor
        standing on its supply pin with its ground pad pointing away has a short supply side and a long return."""
        pairs = r.extra.get("loop")
        if pairs is None:                      # [(cap, ic, [(cap pad, [ic pads])])], once per rule
            pairs = []
            ics = [i for i in r.parts if len(self.g[i].pads) > 2]
            for c in r.parts:
                if len(self.g[c].pads) != 2:
                    continue
                for u in ics:
                    legs = [(k, [q for q, p in enumerate(self.g[u].pads) if p[5] and p[5] == self.g[c].pads[k][5]])
                            for k in (0, 1)]
                    if all(q for _, q in legs):
                        pairs.append((c, u, legs))
            r.extra["loop"] = pairs
        return [(c, u, [min(rect_dist(self.pad_rect(c, k, s), self.pad_rect(u, q, s)) for q in qs) for k, qs in legs])
                for c, u, legs in pairs]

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

    # ---- hierarchy: functional blocks as rigid clusters during global annealing
    CLUSTER_DMAX = 6.0       # near rules up to this distance bind a satellite to its target
    CLUSTER_PHASE = 0.5      # share of the annealing run with rigid clusters

    def build_clusters(self) -> dict:
        """Satellites (small parts bound by near rules: decoupling, boot caps, ESD, pull-ups)
        are pre-placed around their anchor once; during the first annealing phase the
        cluster moves as one body. Returns {anchor: [(member, dx, dy, dr)]}."""
        parent = list(range(self.n))

        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        def area(i):
            r = self.g[i].rect
            return (r[2] - r[0]) * (r[3] - r[1])

        edge_root = {i for i in range(self.n) if self.g[i].edge}
        for r in self.rules:
            if r.kind != "near" or not r.target or r.max_mm > self.CLUSTER_DMAX:
                continue
            i, t = r.parts[0], r.target[0]
            if self.g[i].edge or self.g[i].keepouts or area(i) > area(t):
                continue
            a, b = find(i), find(t)
            if a == b:
                continue
            ea = any(find(e) == a for e in edge_root)
            eb = any(find(e) == b for e in edge_root)
            if ea and eb:
                continue
            parent[a] = b
        groups: dict[int, list[int]] = {}
        for i in range(self.n):
            groups.setdefault(find(i), []).append(i)
        clusters = {}
        for mem in groups.values():
            if len(mem) < 2:
                continue
            edges = [i for i in mem if self.g[i].edge]
            anc = edges[0] if edges else max(mem, key=lambda i: (bool(self.g[i].keepouts), area(i), len(self.g[i].pads)))
            sats = self._preplace(anc, [i for i in mem if i != anc])
            if sats:
                clusters[anc] = sats
        self.clusters = clusters
        self.cluster_of = {m: a for a, ms in clusters.items() for m, *_ in ms}
        for a in clusters:
            self.cluster_of[a] = a
        return clusters

    def _preplace(self, anc: int, sats: list[int], step: float = 0.25) -> list:
        """Greedy placement of satellites around the anchor at the origin (rotation 0):
        facing parts, then closest-rule first, each at the cheapest spot that overlaps nothing placed."""
        far = 1e4
        s = [[far + 50 * i for i in range(self.n)], [far] * self.n, [0] * self.n, [None] * self.n, [0.0] * self.n]
        s[0][anc], s[1][anc] = 0.0, 0.0
        placed = {anc}
        out = []
        todo = list(sats)
        rules_of = {i: [k for k in self.part_rules[i]] for i in sats}

        def ready(k):
            r = self.rules[k]
            return all(p in placed for p in r.parts) and (not r.target or r.target[0] in placed)

        while todo:
            # next: a satellite with a near rule whose target is already placed, tightest first
            cand = []
            for i in todo:
                ks = [k for k in rules_of[i] if self.rules[k].kind == "near" and self.rules[k].parts[0] == i
                      and self.rules[k].target[0] in placed]
                if ks:                         # facing parts first: their strip must be free for the guards
                    cand.append((not any(self.rules[k].extra.get("facing") for k in ks),
                                 min(self.rules[k].max_mm for k in ks), i, ks))
            if not cand:
                break
            _, _, i, ks = min(cand)
            todo.remove(i)
            r0 = self.rules[min(ks, key=lambda k: self.rules[k].max_mm)]
            ti, pin = r0.target
            kk = next((k for k, p in enumerate(self.g[ti].pads) if p[0] == pin), None) if pin else None
            if kk is not None:
                cx, cy = self.pad_xy(ti, kk, s)
            else:
                a = self.rect(ti, s)
                cx, cy = (a[0] + a[2]) / 2, (a[1] + a[3]) / 2
            g = self.g[i].rect
            rad = r0.max_mm + max(g[2] - g[0], g[3] - g[1]) + (0 if pin else max(self.rect(ti, s)[2] - self.rect(ti, s)[0],
                                                                                 self.rect(ti, s)[3] - self.rect(ti, s)[1]) / 2)
            nets = self.part_nets[i]
            best = None
            steps = int(rad / step)
            placed.add(i)
            for dx in range(-steps, steps + 1):
                for dy in range(-steps, steps + 1):
                    for rr in (0, 90, 180, 270):
                        s[0][i], s[1][i], s[2][i] = cx + dx * step, cy + dy * step, rr
                        a = self.rect(i, s)
                        if any(_overlap(a, self.rect(j, s), self.GAP) > 0 or
                               any(_overlap(a, k) > 0 for k in self.keeps(j, s)) for j in placed if j != i):
                            continue
                        c = sum(self.rule_cost(k, s) for k in rules_of[i] if ready(k))
                        for n in nets:
                            pts = [self.pad_xy(j, k, s) for j, k in self.nets[n] if j in placed]
                            if len(pts) > 1:
                                xs, ys = [p[0] for p in pts], [p[1] for p in pts]
                                c += self.net_w[n] * (max(xs) - min(xs) + max(ys) - min(ys))
                        if best is None or c < best[0]:
                            best = (c, s[0][i], s[1][i], rr)
            if best is None:
                placed.discard(i)
                s[0][i] = far + 50 * i
                continue
            s[0][i], s[1][i], s[2][i] = best[1], best[2], best[3]
            out.append((i, best[1], best[2], best[3]))
        return out

    def place_cluster(self, a: int, s) -> None:
        """Put the satellites of anchor a at their offsets for the anchor's pose."""
        X, Y, R = s[0][a], s[1][a], s[2][a]
        for m, dx, dy, dr in self.clusters[a]:
            ox, oy = rot_pt(dx, dy, R)
            s[0][m], s[1][m], s[2][m] = X + ox, Y + oy, (dr + R) % 360

    def local_set(self, parts, s) -> float:
        nets = {n for i in parts for n in self.part_nets[i]}
        rules = {k for i in parts for k in self.part_rules[i]}
        c = sum(self.net_cost(n, s) for n in nets)
        c += sum(self.pairs_of(i, s) + self.self_cost(i, s) for i in parts)
        c += sum(self.rule_cost(k, s) for k in rules)
        return c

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
        for i, (x, y, r) in self.pinned.items():
            xs[i], ys[i], rs[i] = x, y, r
        st = [xs, ys, rs, es, ts]
        for a in getattr(self, "clusters", {}):
            self.place_cluster(a, st)
        return st

    def anneal(self, seed: int = 1, iters: int = 60000, init=None, t_scale: float = 1.0,
               hard0: float = 0.2) -> Result:
        rng = random.Random(seed)
        self.hard = hard0
        s = init or self.initial(rng)
        cost = self.total(s)
        stages = 8
        free = [i for i in range(self.n) if not self.g[i].edge and i not in self.fixed]
        edge = [i for i in range(self.n) if self.g[i].edge and i not in self.fixed]
        # temperature from typical uphill moves
        T0 = max(5.0, cost / self.n * 0.5) * t_scale
        Tend = 0.02
        span = max(self.W, self.H)
        best = (cost, [list(v) for v in s])
        rigid_until = int(iters * self.CLUSTER_PHASE) if self.clusters else 0
        for it in range(iters):
            if it == rigid_until and it:
                cost = self.total(s)
                best = (cost, [list(v) for v in s])
            if it < rigid_until:
                cost = self._rigid_move(s, rng, cost, T0, Tend, it, iters, span, free, edge)
                if cost < best[0] - 1e-9:
                    best = (cost, [list(v) for v in s])
                if it % (iters // stages) == 0 and it:
                    self.hard = min(self.HARD_MAX, self.hard * 2.3)
                    cost = self.total(s)
                    best = (cost, [list(v) for v in s])
                continue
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
        self.relegalised = False
        self.snap(s)
        res = self.result(s, seed)
        if self.relegalised:
            res.breakdown["relegalised"] = True
        return res

    SNAP = 0.05               # the board writer's position grid

    def snap(self, s) -> None:
        """Round positions to the writer's grid here, so a part that just clears its
        neighbour cannot overlap it after rounding; nudge any part that does."""
        g = self.SNAP
        for i in range(self.n):
            s[0][i] = round(round(s[0][i] / g) * g, 4)
            s[1][i] = round(round(s[1][i] / g) * g, 4)
        for i in range(self.n):
            if self.g[i].edge or i in self.fixed or self._bad(i, s) <= 1e-9:
                continue
            x0, y0 = s[0][i], s[1][i]
            best = None
            for k in range(1, 7):
                for dx in range(-k, k + 1):
                    for dy in range(-k, k + 1):
                        if max(abs(dx), abs(dy)) != k:
                            continue
                        s[0][i], s[1][i] = round(x0 + dx * g, 4), round(y0 + dy * g, 4)
                        if self._bad(i, s) <= 1e-9:
                            c = self.local(i, s)
                            if best is None or c < best[0]:
                                best = (c, s[0][i], s[1][i])
                if best:
                    break
            s[0][i], s[1][i] = (best[1], best[2]) if best else (x0, y0)
        if any(self._bad(i, s) > 1e-9 for i in range(self.n) if i not in self.fixed):
            # rounding broke a dense cluster with no free grid spot within 0.3 mm: search wider;
            # the rings' 0.25 mm steps keep the snapped positions on the grid. pick() prefers seeds
            # that needed no such repair (bench: a repaired gateway seed routed worse, 1 → 3 open)
            self.legalise(s, radius=10.0)
            self.relegalised = True

    def _rigid_move(self, s, rng, cost, T0, Tend, it, iters, span, free, edge) -> float:
        """One annealing move with clusters held rigid (first phase)."""
        T = T0 * (Tend / T0) ** (it / iters)
        frac = T / T0
        u = rng.random()
        if edge and u < 0.12:
            i = rng.choice(edge)
        else:
            i = self.cluster_of.get(rng.choice(free), None)
            i = i if i is not None else rng.choice(free)
            i = self.cluster_of.get(i, i)
        group = [i] + [m for m, *_ in self.clusters.get(i, [])]
        old = [(j, s[0][j], s[1][j], s[2][j], s[3][j], s[4][j]) for j in group]
        before = self.local_set(group, s)
        if self.g[i].edge:
            if rng.random() < 0.15:
                s[3][i] = self.g[i].fixed_edge or rng.choice(EDGES)
                s[4][i] = rng.uniform(0, span)
            else:
                s[4][i] += rng.gauss(0, max(0.5, span * 0.3 * frac))
            s[0][i], s[1][i], s[2][i] = self.edge_pose(i, s[3][i], s[4][i])
        elif rng.random() < 0.12:
            s[2][i] = rng.choice((0, 90, 180, 270))
        else:
            sig = max(0.3, span * 0.35 * frac)
            s[0][i] = min(max(s[0][i] + rng.gauss(0, sig), -2), self.W + 2)
            s[1][i] = min(max(s[1][i] + rng.gauss(0, sig), -2), self.H + 2)
        if i in self.clusters:
            self.place_cluster(i, s)
        d = self.local_set(group, s) - before
        if d <= 0 or rng.random() < math.exp(-d / T):
            return cost + d
        for j, x, y, r, e, t in old:
            s[0][j], s[1][j], s[2][j], s[3][j], s[4][j] = x, y, r, e, t
        return cost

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
            if edge_bad(i) <= 1e-9 or i in self.fixed:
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
        order = sorted((i for i in range(self.n) if not self.g[i].edge and i not in self.fixed),
                       key=lambda i: (self.g[i].rect[2] - self.g[i].rect[0]) * (self.g[i].rect[3] - self.g[i].rect[1]))
        rings = _rings(step, radius)
        hopeless: set[int] = set()              # no legal spot anywhere in reach: not searched again
        for _ in range(3):
            moved = False
            for i in order:
                if i in hopeless or self._bad(i, s) <= 1e-9:
                    continue
                moved = True
                x0, y0, r0 = s[0][i], s[1][i], s[2][i]
                best = None
                for ring in rings:
                    for dx, dy in ring:
                        for r in (r0, (r0 + 90) % 360, (r0 + 180) % 360, (r0 + 270) % 360):
                            s[0][i], s[1][i], s[2][i] = x0 + dx, y0 + dy, r
                            if self._bad(i, s) <= 1e-9:
                                c = self.local(i, s)
                                if best is None or c < best[0]:
                                    best = (c, s[0][i], s[1][i], r)
                    if best:
                        break
                if best:
                    s[0][i], s[1][i], s[2][i] = best[1], best[2], best[3]
                else:
                    s[0][i], s[1][i], s[2][i] = x0, y0, r0
                    hopeless.add(i)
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
            if self.g[i].edge or i in self.fixed:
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
                if j in (i, ti) or self.g[j].edge or j in self.fixed:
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
                if self.g[i].edge or i in self.fixed:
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

    LOOP_MM = 5.0        # tighten_loops searches this far around the IC's courtyard

    def tighten_loops(self, s, step: float = 0.25) -> list[str]:
        """Last step on the chosen placement: move only the switching loops' capacitors so that both of their pads
        sit by the IC's pads (loop_gaps), everything else stays. As a cost during annealing the same term moved the
        whole board (gateway: HPWL +13 %, 6 open connections instead of 2-3). Kept per loop only when legal, cheaper
        and with no rule broken that held before. Returns the moved designators."""
        moved = []
        ok = lambda: sum(not x["ok"] for x in self.rule_report(s))
        self.W_RETURN = self.W_RETURN_TIGHT
        for r in [r for r in self.rules if r.kind == "hot_loop"]:
            pairs = self.loop_gaps(r, s)
            caps = sorted({c: sum(g) for c, _, g in pairs}.items(), key=lambda x: x[1])
            caps = [c for c, _ in caps if not self.g[c].edge and c not in self.fixed]
            if not caps:
                continue
            a = self.rect(pairs[0][1], s)
            grid = lambda lo, hi: [round(round(lo / self.SNAP) * self.SNAP + k * step, 4)
                                   for k in range(int((hi - lo) / step) + 1)]
            xs, ys = grid(a[0] - self.LOOP_MM, a[2] + self.LOOP_MM), grid(a[1] - self.LOOP_MM, a[3] + self.LOOP_MM)
            old, bad0, before = [list(v) for v in s], ok(), self.total(s)
            u = pairs[0][1]                        # the block's other two-pad parts step aside when in the way
            aside = [j for j in range(self.n) if self.g[j].instance == self.g[u].instance and len(self.g[j].pads) == 2
                     and j not in caps and not self.g[j].edge and j not in self.fixed]

            def best_spot(i, skip):
                pose = (s[0][i], s[1][i], s[2][i])
                best = None
                for p in [pose] + [(x, y, q) for x in xs for y in ys for q in (0, 90, 180, 270)]:
                    s[0][i], s[1][i], s[2][i] = p
                    if self.pairs_of(i, s, skip=skip) + self.self_cost(i, s) > 1e-9:
                        continue
                    c = self.local(i, s) - self.pairs_of(i, s)
                    if best is None or c < best[0] - 1e-6:
                        best = (c, p)
                s[0][i], s[1][i], s[2][i] = best[1] if best else pose

            for skip in (set(), set(aside)):       # first without touching the others
                for k, i in enumerate(caps):       # nearest first; the ones after it make room and follow
                    best_spot(i, set(caps[k + 1:]) | skip)
                for j in sorted(skip):
                    if self._bad(j, s) > 1e-9:
                        best_spot(j, set())
                if all(self._bad(i, s) <= 1e-9 for i in caps + aside) and self.total(s) < before - 1e-6 \
                        and ok() <= bad0:
                    keep = [list(v) for v in s]
                else:
                    keep = old
                for v, o in zip(s, keep):
                    v[:] = o
                if keep is not old:
                    break
            moved += [self.g[i].ref for i in caps + aside
                      if (old[0][i], old[1][i], old[2][i]) != (s[0][i], s[1][i], s[2][i])]
        self.W_RETURN = 0.0
        return moved

    def rule_report(self, s) -> list[dict]:
        out = []
        for k, r in enumerate(self.rules):
            if r.kind == "near":
                d = self.near_dist(r, s)
                out.append({"rule": "near", "label": r.label, "value_mm": round(d, 2), "limit_mm": r.max_mm,
                            "ok": d <= r.max_mm + 1e-6})
            elif r.kind == "noisy":
                worst_ant = min((rect_dist(self.rect(i, s), k) for i in r.parts for e in self.radio
                                 for k in self.antennas(e, s)), default=99)
                worst_mcu = min((rect_dist(self.rect(i, s), self.rect(e, s)) for i in r.parts for e in self.radio),
                                default=99)
                out.append({"rule": "noisy", "label": r.label, "antenna_mm": round(worst_ant, 2),
                            "mcu_mm": round(worst_mcu, 2),
                            "ok": worst_ant >= self.ANT_MM - 1e-6 and worst_mcu >= self.MCU_MM - 1e-6})
            elif r.kind == "hot_loop":
                cs = [self.rect(i, s) for i in r.parts]
                span = max(c[2] for c in cs) - min(c[0] for c in cs) + max(c[3] for c in cs) - min(c[1] for c in cs)
                out.append({"rule": "hot_loop", "label": r.label, "span_mm": round(span, 2), "ok": True,
                            "gaps_mm": {self.g[c].ref: [round(g, 2) for g in gaps]
                                        for c, _, gaps in self.loop_gaps(r, s)}})
            elif r.kind == "apart":
                d = rect_dist(self.rect(r.parts[0], s), self.rect(r.parts[1], s))
                out.append({"rule": "apart", "label": r.label, "value_mm": round(d, 2), "min_mm": r.extra["dmin"],
                            "ok": d >= r.extra["dmin"] - 1e-6})
            elif r.kind == "relative":
                e = self.rel_err(r, s)
                out.append({"rule": "relative", "label": r.label, "error_mm": round(e, 2), "tol_mm": r.extra["tol"],
                            "ok": e <= r.extra["tol"] + 1e-6})
            elif r.kind == "exclude":
                inside = [self.g[i].ref for i in r.parts if _overlap(self.rect(i, s), r.extra["rect"]) > 1e-6]
                out.append({"rule": "height", "label": r.label, "inside": inside, "ok": not inside})
            elif r.kind == "region":
                over = max(_beyond(self.rect(i, s), r.extra["rect"]) for i in r.parts)
                out.append({"rule": "region", "label": r.label, "outside_mm": round(over, 2),
                            "hard": r.extra["hard"], "ok": over <= 1e-6})
        return out

    def rudy(self, s, bin_mm: float = 1.0, top: float = 0.05) -> float:
        """RUDY congestion estimate (rectangular uniform wire density): each non-ground net
        spreads (w+h)/(w·h) of wiring over its pad bounding box. Returns the mean density of the
        busiest `top` fraction of bins (mm of track per mm²): a cheap routability proxy."""
        import math
        nx, ny = max(1, math.ceil(self.W / bin_mm)), max(1, math.ceil(self.H / bin_mm))
        grid = [0.0] * (nx * ny)
        for n, pins in self.nets.items():
            if self.net_w[n] == self.W_GND:
                continue                      # ground goes to the pour
            pts = [self.pad_xy(i, k, s) for i, k in pins]
            x0, x1 = min(p[0] for p in pts), max(p[0] for p in pts)
            y0, y1 = min(p[1] for p in pts), max(p[1] for p in pts)
            w, h = max(x1 - x0, bin_mm), max(y1 - y0, bin_mm)
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            x0, x1, y0, y1 = cx - w / 2, cx + w / 2, cy - h / 2, cy + h / 2
            d = (w + h) / (w * h)
            for bx in range(max(0, int(x0 // bin_mm)), min(nx, int(x1 // bin_mm) + 1)):
                ox = min(x1, (bx + 1) * bin_mm) - max(x0, bx * bin_mm)
                if ox <= 0:
                    continue
                for by in range(max(0, int(y0 // bin_mm)), min(ny, int(y1 // bin_mm) + 1)):
                    oy = min(y1, (by + 1) * bin_mm) - max(y0, by * bin_mm)
                    if oy > 0:
                        grid[by * nx + bx] += d * ox * oy / (bin_mm * bin_mm)
        grid.sort(reverse=True)
        k = max(1, int(len(grid) * top))
        return round(sum(grid[:k]) / k, 3)

    def result(self, s, seed) -> Result:
        v = self.violations(s)
        legal = v["overlap_mm2"] <= 1e-6 and v["outside_mm2"] <= 1e-6
        wl = sum(self.net_cost(n, s) / self.net_w[n] for n in self.nets if self.net_w[n] == self.W_NET)
        return Result(list(s[0]), list(s[1]), list(s[2]), list(s[3]), self.total(s), legal,
                      {**v, "signal_hpwl_mm": round(wl, 1), "rudy_peak": self.rudy(s)}, self.rule_report(s), seed)


def _setup(compiled, pin_net: dict, size, notes: list, spec: Optional[dict], inflate: Optional[dict]):
    """Geometry, rules and a Placer for a design. pin_net uses the board's net names; spec
    nets use the compiler's names, so net weights are mapped through the pins they share."""
    from hardforge.place.spec import build_spec
    spec = spec or build_spec(compiled, size)
    geos = build_geometry(compiled, pin_net, spec=spec)
    rules = build_rules(compiled, geos, notes, spec)
    own = {(pr.ref, pr.pin): n for n, net in compiled.board.nets.items() for pr in net.nodes}
    rename = {own[k]: v for k, v in pin_net.items() if k in own}
    weights = {rename.get(n["name"], n["name"]): n["weight"] for n in spec.get("nets", [])
               if n["weight"] not in (1.0,) and not n.get("plane")}
    # cell inflation (routability repair): extra room around congested parts while placing;
    # the written courtyards stay the footprint's own
    # (a number: every side; four numbers: left, top, right, bottom in the footprint's own frame)
    import dataclasses

    def grow(g):
        v = inflate[g.ref]
        l, t, r, b = (v, v, v, v) if isinstance(v, (int, float)) else v
        return dataclasses.replace(g, rect=(g.rect[0] - l, g.rect[1] - t, g.rect[2] + r, g.rect[3] + b))
    pgeos = [grow(g) if inflate and inflate.get(g.ref) else g for g in geos]
    return geos, Placer(pgeos, rules, size, net_weights=weights)


def _rings(step: float, radius: float) -> list[list[tuple[float, float]]]:
    """Square rings of search offsets around a part, spaced `step` up to 10 mm out and 2·step
    beyond: far spots only matter when the part has nowhere to go nearby, and a full fine
    spiral to 30 mm made legalisation of an over-full board take minutes. (Coarser rings
    from 3 mm on missed the narrow slots an inflated module needs.)"""
    out, R = [], 0.0
    while True:
        sp = step if R < 10.0 else 2 * step
        R = round(R + sp, 6)
        if R > radius + 1e-9:
            return out
        m = max(1, round(R / sp))
        ring = []
        for k in range(-m, m + 1):
            v = k * R / m
            ring += [(v, -R), (v, R)]
            if abs(k) != m:
                ring += [(-R, v), (R, v)]
        out.append(ring)


def _run_seeds(pl: "Placer", jobs: list) -> Result:
    if len(jobs) > 1:
        import concurrent.futures as cf
        import os
        with cf.ProcessPoolExecutor(max_workers=min(len(jobs), os.cpu_count() or 1)) as ex:
            results = list(ex.map(_anneal_job, [(pl, *j) for j in jobs]))
    else:
        results = [_anneal_job((pl, *jobs[0]))]
    return pick(results)


RUDY_SLACK = 0.03     # seeds within 3 % of the best cost compete on congestion


def pick(results: list[Result]) -> Result:
    """Best seed: legal, no post-snap repair, fewest failed rules, lowest cost; among seeds whose cost is within
    RUDY_SLACK of that, the least congested (RUDY peak) — wirelength alone ignores that a
    slightly longer layout can leave the router room."""
    key = lambda r: (not r.legal, bool(r.breakdown.get("relegalised")), sum(not x["ok"] for x in r.rule_report))
    best = min(results, key=lambda r: (*key(r), r.cost))
    near = [r for r in results if key(r) == key(best) and r.cost <= best.cost * (1 + RUDY_SLACK) + 1e-9]
    return min(near, key=lambda r: (r.breakdown.get("rudy_peak", 0.0), r.cost))


def place(compiled, pin_net: dict, size: tuple[float, float], seeds=(1, 2, 3), iters: int = 60000,
          notes: Optional[list] = None, spec: Optional[dict] = None, hier: bool = True,
          inflate: Optional[dict] = None) -> tuple[list[Geo], Result]:
    notes = notes if notes is not None else []
    geos, pl = _setup(compiled, pin_net, size, notes, spec, inflate)
    if hier:
        cl = pl.build_clusters()
        notes.append("clusters: " + "; ".join(f"{geos[a].ref}+{','.join(geos[m].ref for m, *_ in ms)}"
                                               for a, ms in cl.items()))
    res = _run_seeds(pl, [(sd, iters, None, {}) for sd in seeds])
    if res.legal and any(r.kind == "hot_loop" for r in pl.rules):
        s = [list(res.x), list(res.y), list(res.r), list(res.edge), [0.0] * pl.n]
        moved = pl.tighten_loops(s)
        if moved:
            res = pl.result(s, res.seed)
            notes.append("switching loop tightened: " + ", ".join(moved))
    return geos, res


def place_incremental(compiled, pin_net: dict, size: tuple[float, float], prev: dict, changed,
                      seeds=(1, 2, 3, 4), iters: int = 30000, radius: float = 6.0,
                      notes: Optional[list] = None, spec: Optional[dict] = None) -> tuple[list[Geo], Result, list]:
    """ECO placement for conversational edits ("move USB to the top", "add a TVS"): keep the
    previous placement, re-place only the changed/new parts, their rule partners and the
    parts within `radius` mm; widen the radius if that cannot be made legal.
    prev: {ref: (x, y, rot)} in board coordinates. Returns (geos, result, moved refs)."""
    notes = notes if notes is not None else []
    geos, pl = _setup(compiled, pin_net, size, notes, spec, None)
    idx = {g.ref: i for i, g in enumerate(geos)}
    n = pl.n
    s = [[0.0] * n, [0.0] * n, [0] * n, [None] * n, [0.0] * n]
    new = []
    for i, g in enumerate(geos):
        if g.ref in prev:
            s[0][i], s[1][i], s[2][i] = prev[g.ref][0], prev[g.ref][1], int(round(prev[g.ref][2])) % 360
        else:
            new.append(i)
    partners: dict[int, set] = {i: set() for i in range(n)}
    for r in pl.rules:
        grp = set(r.parts) | ({r.target[0]} if r.target else set())
        for i in grp:
            partners[i] |= grp - {i}
    for i in new:                                       # a new part starts next to what it belongs to
        ps = [j for j in partners[i] if j not in new] or \
             [j for nn in pl.part_nets[i] for j, _ in pl.nets[nn] if j not in new and j != i]
        a = pl.rect(ps[0], s) if ps else (pl.W / 2, pl.H / 2, pl.W / 2, pl.H / 2)
        s[0][i], s[1][i] = (a[0] + a[2]) / 2, (a[1] + a[3]) / 2
    for i, g in enumerate(geos):                        # edge parts: recover their side and position
        if not g.edge:
            continue
        a = pl.rect(i, s)
        side = (g.fixed_edge or _nearest_side(pl, i, s)) if i not in new else (g.fixed_edge or "top")
        s[3][i] = side
        s[4][i] = s[0][i] if side in ("top", "bottom") else s[1][i]
        if i in new or side != _nearest_side(pl, i, s):
            s[0][i], s[1][i], s[2][i] = pl.edge_pose(i, side, s[4][i])
    moved = {idx[r] for r in changed if r in idx} | set(new)
    if not moved:                                       # nothing to change: the previous placement as is
        return geos, pl.result(s, 0), []
    # a changed part starts where its rule wants it: region centre, relative offset, new edge
    for r in pl.rules:
        for i in [i for i in r.parts if i in moved and not geos[i].edge]:
            if r.kind == "region":
                rc = r.extra["rect"]
                s[0][i], s[1][i] = (rc[0] + rc[2]) / 2, (rc[1] + rc[3]) / 2
            elif r.kind == "relative" and i == r.parts[0]:
                bx, by = _c(pl.rect(r.target[0], s))
                s[0][i], s[1][i] = bx + r.extra["dx"], by + r.extra["dy"]
    for i in moved:
        g = geos[i]
        if g.edge and g.fixed_edge and g.fixed_edge != _nearest_side(pl, i, s):
            s[3][i] = g.fixed_edge
            s[4][i] = pl.W / 2 if g.fixed_edge in ("top", "bottom") else pl.H / 2
            s[0][i], s[1][i], s[2][i] = pl.edge_pose(i, g.fixed_edge, s[4][i])
    centres = [_c(pl.rect(i, s)) for i in moved]
    if any(geos[i].ref in prev for i in moved):
        old = [list(v) for v in s]
        for i in moved:
            if geos[i].ref in prev:
                old[0][i], old[1][i], old[2][i] = prev[geos[i].ref][0], prev[geos[i].ref][1], int(prev[geos[i].ref][2])
        centres += [_c(pl.rect(i, old)) for i in moved if geos[i].ref in prev]
    best = None
    for attempt in range(3):
        free = set(moved) | {j for i in moved for j in partners[i] if not geos[j].edge}
        for j in range(n):
            if not geos[j].edge and any(math.dist(_c(pl.rect(j, s)), c) < radius for c in centres):
                free.add(j)
        free -= set(pl.pinned)
        pl.fixed = set(range(n)) - free
        res = _run_seeds(pl, [(sd, iters, [list(v) for v in s], {"t_scale": 0.05, "hard0": pl.HARD_MAX * 0.2})
                              for sd in seeds])
        best = res
        if res.legal:
            break
        radius *= 2
        notes.append(f"incremental placement not legal, widening the radius to {radius:g} mm")
    pl.fixed = set(pl.pinned)
    return geos, best, sorted(geos[i].ref for i in free)


def _c(a):
    return (a[0] + a[2]) / 2, (a[1] + a[3]) / 2


def _nearest_side(pl: "Placer", i: int, s) -> str:
    a = pl.rect(i, s)
    return min(zip((a[1], pl.H - a[3], a[0], pl.W - a[2]), ("top", "bottom", "left", "right")),
               key=lambda x: x[0])[1]


def _anneal_job(args):
    pl, sd, iters, init, kw = args
    return pl.anneal(sd, iters, init=init, **kw)
