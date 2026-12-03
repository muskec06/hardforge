"""KiCad 9 board writer (.kicad_pcb + .kicad_pro).

M2.1–M2.2: footprints are copied from the official KiCad library (geometry is never
re-drawn), placed, given nets, and grouped per design block. Rules and net classes
come from a fabrication profile (library/fab/*.yaml). The initial placement is a
deterministic per-block packing; the real placement engine is M2.4.

Verification (kicad_cli.pcb_drc): KiCad's DRC with --schematic-parity proves that
the board has exactly the schematic's footprints and nets.
"""
from __future__ import annotations

import copy
import fnmatch
import json
import math
import uuid as _uuid
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Optional

from hardforge.core import yamlio
from hardforge.eda import sexpr as S
from hardforge.eda.kicad_lib import footprint_dir, load_footprint, load_symbol
from hardforge.eda.kicad_sch import _uid as _sch_uid
from hardforge.eda.sexpr import Sym

KICAD_PCB_VERSION = 20241229
FAB_DIR = Path(__file__).resolve().parent.parent / "library" / "fab"
_NS = _uuid.UUID("0c3f5a8e-4b7d-4e21-9d6a-2b8f1e7c5a90")
ORIGIN = (100.0, 100.0)          # board top-left in KiCad page coordinates
START_UTILISATION = 0.45         # courtyard share of an auto-sized board's first estimate (a sane start)
_UUID_ITEMS = {"property", "fp_text", "fp_line", "fp_rect", "fp_circle", "fp_arc", "fp_poly",
               "fp_curve", "pad", "zone", "group", "fp_text_box", "dimension"}
_LAYERS = [(0, "F.Cu", "signal"), (2, "B.Cu", "signal"), (9, "F.Adhes", "user", "F.Adhesive"),
           (11, "B.Adhes", "user", "B.Adhesive"), (13, "F.Paste", "user"), (15, "B.Paste", "user"),
           (5, "F.SilkS", "user", "F.Silkscreen"), (7, "B.SilkS", "user", "B.Silkscreen"),
           (1, "F.Mask", "user"), (3, "B.Mask", "user"), (17, "Dwgs.User", "user", "User.Drawings"),
           (19, "Cmts.User", "user", "User.Comments"), (21, "Eco1.User", "user", "User.Eco1"),
           (23, "Eco2.User", "user", "User.Eco2"), (25, "Edge.Cuts", "user"), (27, "Margin", "user"),
           (31, "F.CrtYd", "user", "F.Courtyard"), (29, "B.CrtYd", "user", "B.Courtyard"),
           (35, "F.Fab", "user"), (33, "B.Fab", "user")]


def _uid(*parts: str) -> str:
    return str(_uuid.uuid5(_NS, "/".join(parts)))


def _f(v: float) -> Sym:
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return Sym("0" if s in ("-0", "") else s)


def _snap(v: float, g: float = 0.05) -> float:
    return round(round(v / g) * g, 4)


@lru_cache(maxsize=None)
def _mod_tree(lib_id: str) -> list:
    lib, name = lib_id.split(":", 1)
    f = footprint_dir() / f"{lib}.pretty" / f"{name}.kicad_mod"
    return S.parse(f.read_text(encoding="utf-8"))


def copper_layers(fab: dict) -> list[tuple]:
    """KiCad 9 copper layer table for the profile: F.Cu, In1..In(n-2), B.Cu. A layer the profile names in
    `planes` is a 'power' layer (a plane of that net; KiCad's Specctra export keeps the router off it)."""
    n = int(fab.get("layers", 2))
    planes = fab.get("planes") or {}
    inner = [(2 + 2 * i, f"In{i}.Cu", "power" if f"In{i}.Cu" in planes else "signal") for i in range(1, n - 1)]
    return [_LAYERS[0], *inner, _LAYERS[1]]


def load_fab(name: str = "jlcpcb_2layer") -> dict:
    return yamlio.load(FAB_DIR / f"{name}.yaml")


# ---------------------------------------------------------------- data
@dataclass
class Placed:
    ref: str
    instance: str
    lib_id: str
    x: float                     # footprint origin, board coordinates (mm, y down)
    y: float
    rot: float = 0.0
    side: str = "F"
    box: tuple[float, float, float, float] = (0, 0, 0, 0)   # local courtyard bbox (unrotated)


@dataclass
class PcbResult:
    path: Path
    project: Path
    size: tuple[float, float]
    footprints: int
    nets: int
    fits: bool
    utilisation: float             # sum(courtyard area) / board area
    warnings: list[str] = field(default_factory=list)
    adaptations: list[str] = field(default_factory=list)
    placement: dict = field(default_factory=dict)       # engine report (seed, breakdown, rules)
    moved: Optional[list] = None                         # eco: parts that were free to move
    currents: dict = field(default_factory=dict)        # board net -> {amps, need_mm, width_mm, class}
    hv: dict = field(default_factory=dict)              # board net -> clearance mm (high_voltage pins)
    swaps: list = field(default_factory=list)           # [(ref, pin_a, pin_b)] interchangeable pins exchanged


# ---------------------------------------------------------------- geometry helpers
def rect_cover(segments) -> list[tuple[float, float, float, float]]:
    """Exact rectangle decomposition of a rectilinear courtyard outline (horizontal slabs).
    Non-rectilinear outlines fall back to their bounding box."""
    if not segments:
        return []
    if any(abs(x1 - x2) > 1e-6 and abs(y1 - y2) > 1e-6 for x1, y1, x2, y2 in segments):
        xs = [v for s_ in segments for v in (s_[0], s_[2])]
        ys = [v for s_ in segments for v in (s_[1], s_[3])]
        return [(min(xs), min(ys), max(xs), max(ys))]
    vert = [(x1, min(y1, y2), max(y1, y2)) for x1, y1, x2, y2 in segments if abs(x1 - x2) <= 1e-6]
    ys = sorted({round(v, 4) for _, a, b in vert for v in (a, b)})
    out: list[tuple[float, float, float, float]] = []
    for ya, yb in zip(ys, ys[1:]):
        ym = (ya + yb) / 2
        xs = sorted(x for x, a, b in vert if a < ym < b)
        for xa, xb in zip(xs[::2], xs[1::2]):
            prev = next((r for r in out if r[0] == xa and r[2] == xb and abs(r[3] - ya) < 1e-6), None)
            if prev:                                   # merge with the slab above
                out[out.index(prev)] = (xa, prev[1], xb, yb)
            else:
                out.append((xa, ya, xb, yb))
    return out


def _clip(r, w, h):
    x0, y0, x1, y1 = max(r[0], 0), max(r[1], 0), min(r[2], w), min(r[3], h)
    return (x0, y0, x1, y1) if x1 > x0 and y1 > y0 else None


# ---------------------------------------------------------------- packing
def skyline(boxes, x_min: float, y_top: float, x_max: float, gap: float, obstacles=(), grid: float = 0.05):
    """Bottom-left packing in input order. boxes: (key, w, h). Returns {key: (x, y)}.
    Each box goes to the highest free spot (ties -> leftmost) that overlaps nothing placed."""
    placed = [(None, *o) for o in obstacles]          # (key, x, y, w, h)

    def hits(x, y, w, h):
        return any(px < x + w + gap - 1e-9 and x < px + pw + gap - 1e-9 and
                   py < y + h + gap - 1e-9 and y < py + ph + gap - 1e-9 for _, px, py, pw, ph in placed)

    out = {}
    for key, w, h in boxes:
        xs = sorted({x_min, *[px + pw + gap for _, px, _, pw, _ in placed]})
        ys = sorted({y_top, *[py + ph + gap for _, _, py, _, ph in placed]})
        best = None
        for y in ys:
            for x in xs:
                x, y_ = _snap(x, grid), _snap(y, grid)
                if x + w <= x_max + 1e-6 and not hits(x, y_, w, h):
                    best = (x, y_)
                    break
            if best:
                break
        if best is None:
            best = (x_min, _snap(max([py + ph + gap for _, _, py, _, ph in placed] or [y_top]), grid))
        placed.append((key, best[0], best[1], w, h))
        out[key] = best
    return out


# ---------------------------------------------------------------- writer
class PcbWriter:
    def __init__(self, compiled, size: Optional[tuple[float, float]] = None, fab: str = "jlcpcb_2layer",
                 schematic_name: Optional[str] = None,
                 pin_nets: Optional[dict[tuple[str, str], str]] = None):
        self.cd = compiled
        self.board = compiled.board
        self.fab = load_fab(fab)
        self.size = size
        self.sch_name = schematic_name or f"{compiled.design.name}.kicad_sch"
        self.warnings: list[str] = []
        # board net names must be the ones KiCad derives from the schematic (kicad_cli.pin_nets);
        # without kicad-cli the compiler's names are used (valid board, parity reports renames)
        self.pin_net = dict(pin_nets) if pin_nets else {(pr.ref, pr.pin): name
                                    for name, net in self.board.nets.items() for pr in net.nodes}
        self.net_ids = {n: i for i, n in enumerate(sorted(set(self.pin_net.values())), start=1)}
        self.adaptations: list[str] = []
        self.placed: dict[str, Placed] = {}

    # ---------------- geometry
    def _local_box(self, lib_id: str) -> tuple[float, float, float, float]:
        fp = load_footprint(lib_id)
        if fp is None:
            raise FileNotFoundError(f"footprint not found: {lib_id}")
        if fp.courtyard:
            c, b = fp.courtyard, fp.body
            if b and max(b[0] - c[0], b[1] - c[1], c[2] - b[2], c[3] - b[3]) > 5.0:
                # courtyard drawn as an antenna/keep-out envelope (e.g. ESP32 modules):
                # pack by the body; edge/keep-out rules are the placement engine's job (M2.4)
                return (b[0] - 0.5, b[1] - 0.5, b[2] + 0.5, b[3] + 0.5)
            return c
        xs = [p.at[0] + s * p.size[0] / 2 for p in fp.pads for s in (-1, 1)]
        ys = [p.at[1] + s * p.size[1] / 2 for p in fp.pads for s in (-1, 1)]
        self.warnings.append(f"{lib_id}: no courtyard, using pad bbox + 0.25 mm")
        return (min(xs) - 0.25, min(ys) - 0.25, max(xs) + 0.25, max(ys) + 0.25)

    @staticmethod
    def _is_envelope(lib_id: str) -> bool:
        """Courtyard drawn as a keep-out envelope reaching far beyond the body (RF modules)."""
        fp = load_footprint(lib_id)
        c, b = (fp.courtyard, fp.body) if fp else (None, None)
        return bool(c and b and max(b[0] - c[0], b[1] - c[1], c[2] - b[2], c[3] - b[3]) > 5.0)

    def place(self) -> None:
        """Initial placement: footprints packed per block, blocks packed into the outline.
        Parts with a keep-out envelope (antenna modules) are anchored first at the top-left
        corner with the envelope towards the board edge; the on-board part of the envelope
        becomes an obstacle. Real edge/keep-out optimisation is the placement engine (M2.4)."""
        gap = float(self.fab["rules"].get("courtyard_gap", 0.25))
        by_inst: dict[str, list] = {}
        anchored = []
        for ref, pi in self.cd.parts.items():
            if self._is_envelope(pi.footprint):
                anchored.append(pi)
                continue
            by_inst.setdefault(pi.instance, []).append(pi)
        clusters = []
        total = 0.0
        for inst in self.cd.design.blocks:
            parts = sorted(by_inst.get(inst, []), key=lambda p: -self._area(p.footprint))
            boxes = []
            for pi in parts:
                b = self._local_box(pi.footprint)
                boxes.append((pi.ref, b[2] - b[0], b[3] - b[1]))
                total += (b[2] - b[0]) * (b[3] - b[1])
            if not boxes:
                continue
            area = sum(w * h for _, w, h in boxes)
            row = max(max(w for _, w, _ in boxes), math.sqrt(area) * 1.3)
            pos = skyline(boxes, 0, 0, row, gap)
            cw = max(pos[k][0] + w for k, w, _ in boxes)
            ch = max(pos[k][1] + h for k, _, h in boxes)
            clusters.append((inst, cw, ch, pos, parts))
        for pi in anchored:
            b = load_footprint(pi.footprint).body
            total += (b[2] - b[0] + 1) * (b[3] - b[1] + 1)
        if self.size is None:
            side = math.sqrt(total / START_UTILISATION)
            self.size = (round(side * 1.3), round(side / 1.3))
        bw, bh = self.size
        margin = 1.0
        obstacles = []
        ax = margin
        for pi in anchored:
            fp = load_footprint(pi.footprint)
            b = fp.body
            ox, oy = ax - b[0], -b[1]             # body flush with the top edge, envelope off-board
            self.placed[pi.ref] = Placed(pi.ref, pi.instance, pi.footprint, _snap(ox), _snap(oy), 0.0, "F",
                                         self._local_box(pi.footprint))
            for r in rect_cover(fp.courtyard_segments):
                c = _clip((ox + r[0], oy + r[1], ox + r[2], oy + r[3]), bw, bh)
                if c:
                    obstacles.append((c[0], c[1], c[2] - c[0], c[3] - c[1]))
            ax += b[2] - b[0] + gap
        self.anchored = [pi.ref for pi in anchored]
        self.courtyard_area = total
        order = sorted(clusters, key=lambda c: -c[1] * c[2])
        bpos = skyline([(c[0], c[1], c[2]) for c in order], margin, margin, bw - margin, gap * 2,
                       obstacles=obstacles)
        self.fits = all(bpos[c[0]][1] + c[2] <= bh - margin + 1e-6 for c in order)
        if not self.fits:
            need = max(bpos[c[0]][1] + c[2] for c in order) + margin
            self.warnings.append(f"initial packing needs {bw:g}×{need:.1f} mm; board is {bw:g}×{bh:g} mm "
                                 f"(courtyards use {100 * total / (bw * bh):.0f} % of the area)")
        for inst, cw, ch, pos, parts in clusters:
            bx, by = bpos[inst]
            for pi in parts:
                b = self._local_box(pi.footprint)
                x, y = pos[pi.ref]
                self.placed[pi.ref] = Placed(pi.ref, inst, pi.footprint, _snap(bx + x - b[0]),
                                             _snap(by + y - b[1]), 0.0, "F", b)

    def place_engine(self, seeds=(1, 2, 3), iters: int = 60000, spec: Optional[dict] = None,
                     inflate: Optional[dict] = None) -> None:
        """M2.4 placement engine (hardforge.place.engine)."""
        from hardforge.place.engine import place
        if self.size is None:
            self.place()                       # packing estimates a board size
            self.placed.clear()
        notes: list[str] = []
        geos, res = place(self.cd, self.pin_net, self.size, seeds=seeds, iters=iters, notes=notes, spec=spec,
                          inflate=inflate)
        self.warnings += notes
        for g, x, y, r in zip(geos, res.x, res.y, res.r):
            self.placed[g.ref] = Placed(g.ref, g.instance, g.lib_id, _snap(x), _snap(y), float(r), "F", g.rect)
        self.fits = res.legal
        self.engine_result = res
        self.courtyard_area = sum((g.rect[2] - g.rect[0]) * (g.rect[3] - g.rect[1]) for g in geos)
        if not res.legal:
            self.warnings.append(f"placement not legal at {self.size[0]:g}×{self.size[1]:g} mm: {res.breakdown}")

    def place_eco(self, prev: dict, changed, seeds=(1, 2, 3, 4), iters: int = 30000,
                  spec: Optional[dict] = None) -> list[str]:
        """Incremental placement: keep `prev` ({ref: (x, y, rot)} board mm), re-place the
        changed parts and their neighbourhood. Returns the refs that were free to move."""
        from hardforge.place.engine import place_incremental
        notes: list[str] = []
        geos, res, moved = place_incremental(self.cd, self.pin_net, self.size, prev, changed, seeds=seeds,
                                             iters=iters, notes=notes, spec=spec)
        self.warnings += notes
        for g, x, y, r in zip(geos, res.x, res.y, res.r):
            self.placed[g.ref] = Placed(g.ref, g.instance, g.lib_id, _snap(x), _snap(y), float(r), "F", g.rect)
        self.fits = res.legal
        self.engine_result = res
        self.courtyard_area = sum((g.rect[2] - g.rect[0]) * (g.rect[3] - g.rect[1]) for g in geos)
        if not res.legal:
            self.warnings.append(f"incremental placement not legal: {res.breakdown}")
        return moved

    def _placement_report(self) -> dict:
        r = getattr(self, "engine_result", None)
        if r is None:
            return {}
        return {"seed": r.seed, "legal": r.legal, "cost": round(r.cost, 1), "breakdown": r.breakdown,
                "rules": r.rule_report}

    def _area(self, lib_id: str) -> float:
        b = self._local_box(lib_id)
        return (b[2] - b[0]) * (b[3] - b[1])

    # ---------------- emit
    SILK_H, SILK_T = 0.8, 0.15        # JLCPCB minimum legible silkscreen text

    def _place_refs(self) -> dict[str, Optional[tuple[float, float]]]:
        """Reference designators on the silkscreen: for each footprint the first spot around
        its courtyard that touches no pad, no other courtyard, no other text and stays on the
        board. None = no room -> hidden (assembly at JLCPCB does not need it)."""
        from hardforge.place.engine import _overlap, rot_pt, rot_rect
        W, H = self.size
        crt, pads = {}, []
        for ref, p in self.placed.items():
            r = int(p.rot) % 360
            b = rot_rect(p.box, r)
            crt[ref] = (p.x + b[0], p.y + b[1], p.x + b[2], p.y + b[3])
            for pd in load_footprint(p.lib_id).pads:
                cx, cy = rot_pt(pd.at[0], pd.at[1], r)
                w, h = pd.size if round(pd.at[2] + r) % 180 == 0 else (pd.size[1], pd.size[0])
                pads.append((p.x + cx - w / 2 - .15, p.y + cy - h / 2 - .15, p.x + cx + w / 2 + .15, p.y + cy + h / 2 + .15))
        silk = []                                     # footprint silkscreen graphics
        for ref, p in self.placed.items():
            r = int(p.rot) % 360
            for g in _mod_tree(p.lib_id)[2:]:
                if not isinstance(g, list) or str(g[0]) not in ("fp_line", "fp_rect", "fp_poly", "fp_circle", "fp_arc"):
                    continue
                if S.value(g, "layer") != "F.SilkS":
                    continue
                pts = [(float(c[1]), float(c[2])) for k in ("start", "end", "mid", "center") for c in [S.child(g, k)] if c]
                pts += [(float(xy[1]), float(xy[2])) for xy in S.children(S.child(g, "pts") or [], "xy")]
                if str(g[0]) == "fp_circle" and len(pts) >= 2:
                    rad = math.dist(pts[0], pts[1])
                    pts = [(pts[0][0] - rad, pts[0][1] - rad), (pts[0][0] + rad, pts[0][1] + rad)]
                if not pts:
                    continue
                q = [rot_pt(x, y, r) for x, y in pts]
                silk.append((p.x + min(v[0] for v in q) - .1, p.y + min(v[1] for v in q) - .1,
                             p.x + max(v[0] for v in q) + .1, p.y + max(v[1] for v in q) + .1))
        texts: list = []
        out: dict[str, Optional[tuple[float, float]]] = {}
        h = self.SILK_H + self.SILK_T + 0.1        # glyph box incl. stroke, plus margin
        for ref in sorted(self.placed, key=lambda r: -(crt[r][2] - crt[r][0]) * (crt[r][3] - crt[r][1])):
            c = crt[ref]
            w = len(ref) * h * 1.0 + 0.4        # stroke font advance ≈ 0.9 h, plus stroke and margin
            cx, cy = (c[0] + c[2]) / 2, (c[1] + c[3]) / 2
            g = 0.15
            cands = [(cx, c[1] - g - h / 2), (cx, c[3] + g + h / 2), (c[0] - g - w / 2, cy), (c[2] + g + w / 2, cy),
                     (c[0] + w / 2, c[1] - g - h / 2), (c[2] - w / 2, c[1] - g - h / 2),
                     (c[0] + w / 2, c[3] + g + h / 2), (c[2] - w / 2, c[3] + g + h / 2)]
            if (c[2] - c[0]) > w + 4 and (c[3] - c[1]) > h + 4:      # big parts: inside, off the pads
                cands += [(cx, cy), (cx, c[1] + h + 1), (cx, c[3] - h - 1)]
            out[ref] = None
            for tx, ty in cands:
                t = (tx - w / 2, ty - h / 2, tx + w / 2, ty + h / 2)
                if t[0] < 0.3 or t[1] < 0.3 or t[2] > W - 0.3 or t[3] > H - 0.3:
                    continue
                inside_own = t[0] >= c[0] and t[2] <= c[2] and t[1] >= c[1] and t[3] <= c[3]
                tg = (t[0] - .15, t[1] - .15, t[2] + .15, t[3] + .15)
                if any(_overlap(t, q) > 0 for q in pads) or any(_overlap(tg, q) > 0 for q in texts):
                    continue
                if any(_overlap(t, q) > 0 for q in silk):
                    continue
                if any(_overlap(t, crt[o]) > 0 for o in crt if o != ref):
                    continue
                if not inside_own and _overlap(t, c) > 0:
                    continue
                texts.append(t)
                out[ref] = (tx, ty)
                break
        self.hidden_refs = sorted(r for r, v in out.items() if v is None)
        return out

    SILK_EDGE = 0.1          # silkscreen kept this far inside the board outline

    def _clip_silk(self, item: list, p: Placed) -> list[list]:
        """Silkscreen of a footprint that overhangs the board edge (connectors, RF modules) is cut
        at the outline instead of being plotted off-board (KiCad: silk_edge_clearance): lines and
        rectangle sides are clipped, other shapes are dropped when any point leaves the board."""
        from hardforge.place.engine import rot_pt
        W, H = self.size
        m = self.SILK_EDGE
        box = (m, m, W - m, H - m)
        r = int(p.rot)

        def to_board(x, y):
            dx, dy = rot_pt(x, y, r)
            return p.x + dx, p.y + dy

        def to_local(bx, by):
            return rot_pt(bx - p.x, by - p.y, (360 - r) % 360)

        def inside(x, y):
            return box[0] - 1e-6 <= x <= box[2] + 1e-6 and box[1] - 1e-6 <= y <= box[3] + 1e-6

        tag = str(item[0])
        if tag in ("fp_line", "fp_rect"):
            s, e = S.child(item, "start"), S.child(item, "end")
            x0, y0, x1, y1 = float(s[1]), float(s[2]), float(e[1]), float(e[2])
            segs = [(x0, y0, x1, y1)] if tag == "fp_line" else \
                [(x0, y0, x1, y0), (x1, y0, x1, y1), (x1, y1, x0, y1), (x0, y1, x0, y0)]
            if all(inside(*to_board(a, b)) and inside(*to_board(c, d)) for a, b, c, d in segs):
                return [item]                    # on the board: untouched (no library mismatch)
            out = []
            for a, b, c, d in segs:
                pa, pb = to_board(a, b), to_board(c, d)
                cl = _clip_segment(pa, pb, box)
                if cl is None:
                    continue
                (la, lb), (lc, ld) = to_local(*cl[0]), to_local(*cl[1])
                keep = [c2 for c2 in item[1:] if isinstance(c2, list) and str(c2[0]) in ("stroke", "layer")]
                out.append([Sym("fp_line"), [Sym("start"), _f(la), _f(lb)], [Sym("end"), _f(lc), _f(ld)], *keep])
            return out
        pts = []

        def walk(n):
            for c in n:
                if isinstance(c, list) and c:
                    if str(c[0]) in ("xy", "start", "end", "mid", "center") and len(c) >= 3:
                        pts.append(to_board(float(c[1]), float(c[2])))
                    else:
                        walk(c)
        walk(item)
        return [item] if all(inside(*q) for q in pts) else []

    @staticmethod
    def _zone_to_board(node, p: Placed) -> None:
        """Footprint zones (e.g. an RF module's antenna keep-out) are stored in board
        coordinates in a .kicad_pcb, unlike every other footprint item."""
        from hardforge.place.engine import rot_pt
        ox, oy = ORIGIN

        def walk(n):
            for c in n:
                if isinstance(c, list) and c:
                    if str(c[0]) == "xy" and len(c) >= 3:
                        x, y = rot_pt(float(c[1]), float(c[2]), int(p.rot))
                        c[1], c[2] = _f(ox + p.x + x), _f(oy + p.y + y)
                    else:
                        walk(c)
        walk(node)

    def _footprint(self, p: Placed) -> list:
        pi = self.cd.parts[p.ref]
        src = copy.deepcopy(_mod_tree(p.lib_id))
        node: list = [Sym("footprint"), p.lib_id]
        ox, oy = ORIGIN
        head = [[Sym("layer"), "F.Cu"], [Sym("uuid"), _uid("fp", p.ref)],
                [Sym("at"), _f(ox + p.x), _f(oy + p.y), *([_f(p.rot)] if p.rot else [])]]
        body = []
        # a footprint that draws its own solder-mask opening over several pads (U.FL: one window over signal and
        # ground) means that bridge; KiCad's DRC only accepts it with the footprint's allow_soldermask_bridges
        mask_art = any(isinstance(it, list) and str(it[0]) in ("fp_rect", "fp_poly", "fp_line", "fp_circle")
                       and S.value(it, "layer") in ("F.Mask", "B.Mask") for it in src[2:])
        for item in src[2:]:
            if not isinstance(item, list):
                continue
            tag = str(item[0])
            if tag in ("version", "generator", "generator_version", "layer"):
                continue
            if tag == "attr" and mask_art and not any(str(x) == "allow_soldermask_bridges" for x in item[1:]):
                item = [*item, Sym("allow_soldermask_bridges")]
            if tag == "property":
                name = item[1]
                if name == "Reference":
                    item[2] = p.ref
                    self._set_ref_text(item, p)
                elif name == "Value":
                    item[2] = pi.value
            placed_ref = tag == "property" and item[1] == "Reference" and getattr(self, "ref_pos", None) is not None
            if tag in ("property", "fp_text", "pad") and p.rot and not placed_ref:
                at = S.child(item, "at")
                if at is not None:
                    ang = float(at[3]) if len(at) > 3 else 0.0
                    at[3:] = [_f((ang + p.rot) % 360)]
            if tag == "zone":
                self._zone_to_board(item, p)
            if tag in ("fp_line", "fp_rect", "fp_poly", "fp_arc", "fp_circle") and \
                    S.value(item, "layer") in ("F.SilkS", "B.SilkS"):
                for piece in self._clip_silk(item, p):
                    if S.child(piece, "uuid") is None:
                        piece.append([Sym("uuid"), _uid("fpitem", p.ref, tag, str(len(body)))])
                    body.append(piece)
                continue
            if tag == "pad":
                self._adapt_pad(p.ref, item)
                net = self.pin_net.get((p.ref, str(item[1])))
                if net is not None:
                    item.append([Sym("net"), self.net_ids[net], net])
            if tag in _UUID_ITEMS and S.child(item, "uuid") is None:
                item.append([Sym("uuid"), _uid("fpitem", p.ref, tag, str(len(body)))])
            body.append(item)
        props = [b for b in body if str(b[0]) == "property"]
        rest = [b for b in body if str(b[0]) != "property"]
        extra = []
        # KiCad 10 parity: the footprint carries every field of its schematic symbol with the same value, as
        # "Update PCB from Schematic" writes it: library fields (Datasheet, Description, Sim.*; not the
        # library-only ki_* ones, which kicad_sch keeps off the instance) and our own (MPN, LCSC, HF_Block, …)
        comp = self.board.components.get(p.ref)
        sym = load_symbol(self.cd.parts[p.ref].symbol) if p.ref in self.cd.parts else None
        props_all = dict(sym.properties) if sym else {}
        while sym and sym.extends:                     # a derived symbol inherits its parent's fields (Sim.*)
            sym = load_symbol(f"{sym.lib}:{sym.extends}")
            props_all = {**(sym.properties if sym else {}), **props_all}
        want = {k: v for k, v in props_all.items()
                if k not in ("Reference", "Value", "Footprint") and not k.startswith("ki_")}
        want.update({k: v for k, v in (comp.fields.items() if comp else ()) if v})
        for b in props:
            if str(b[1]) in want:
                b[2] = want.pop(str(b[1]))
        fields = want
        for k, v in fields.items():
            if v:
                extra.append([Sym("property"), k, v, [Sym("at"), 0, 0, 0], [Sym("layer"), "F.Fab"],
                              [Sym("hide"), Sym("yes")], [Sym("uuid"), _uid("fpprop", p.ref, k)],
                              [Sym("effects"), [Sym("font"), [Sym("size"), 1, 1], [Sym("thickness"), 0.15]]]])
        link = [[Sym("path"), f"/{_sch_uid('sym', p.ref, '1')}"], [Sym("sheetname"), "/"],
                [Sym("sheetfile"), self.sch_name]]
        return node + head + props + extra + link + rest

    def _set_ref_text(self, item: list, p: Placed) -> None:
        pos = self.ref_pos.get(p.ref, "keep") if hasattr(self, "ref_pos") else "keep"
        if pos == "keep":
            return
        from hardforge.place.engine import rot_pt
        for k in range(len(item) - 1, 2, -1):
            if isinstance(item[k], list) and str(item[k][0]) in ("at", "hide", "effects"):
                del item[k]
        if pos is None:
            item[3:3] = [[Sym("at"), 0, 0, 0], [Sym("hide"), Sym("yes")]]
        else:
            lx, ly = rot_pt(pos[0] - p.x, pos[1] - p.y, -int(p.rot))      # board -> footprint frame
            item[3:3] = [[Sym("at"), _f(lx), _f(ly), 0]]
        item.append([Sym("effects"), [Sym("font"), [Sym("size"), _f(self.SILK_H), _f(self.SILK_H)],
                                      [Sym("thickness"), _f(self.SILK_T)]]])

    def _adapt_pad(self, ref: str, pad: list) -> None:
        """Fab profile adaptation: heat-sink vias below the fab's minimum hole are enlarged."""
        drill = S.child(pad, "drill")
        if drill is None or len(drill) < 2 or isinstance(drill[1], list) or str(drill[1]) == "oval":
            return
        dmin = float(self.fab["rules"].get("min_through_hole_diameter", 0))
        d = float(drill[1])
        if d >= dmin - 1e-9:
            return
        heatsink = any(isinstance(x, list) and str(x[0]) == "property" and "heatsink" in str(x[1]) for x in pad)
        msg = f"{ref} pad {pad[1]}: drill {d:g} mm < fab minimum {dmin:g} mm"
        if heatsink:
            drill[1] = _f(dmin)
            note = f"{msg} → enlarged to {dmin:g} mm (thermal via)"
        else:
            note = f"{msg} — not adapted (not a thermal via); choose another footprint or fab profile"
            self.warnings.append(note)
        if note not in self.adaptations:
            self.adaptations.append(note)

    def _header(self) -> list:
        layers = [Sym("layers")]
        for lay in copper_layers(self.fab) + _LAYERS[2:]:
            layers.append([lay[0], lay[1], Sym(lay[2]), *lay[3:]])
        th = float(self.fab.get("thickness_mm", 1.6))
        return [Sym("kicad_pcb"), [Sym("version"), KICAD_PCB_VERSION], [Sym("generator"), "hardforge"],
                [Sym("generator_version"), "0.3"],
                [Sym("general"), [Sym("thickness"), _f(th)], [Sym("legacy_teardrops"), Sym("no")]],
                [Sym("paper"), "A4"], layers,
                [Sym("setup"), [Sym("pad_to_mask_clearance"), 0],
                 *([[Sym("solder_mask_min_width"), _f(self.fab["rules"]["solder_mask_min_width"])]]
                   if self.fab["rules"].get("solder_mask_min_width") else []),
                 [Sym("allow_soldermask_bridges_in_footprints"), Sym("no")],
                 [Sym("tenting"), Sym("front"), Sym("back")]]]

    def _outline(self) -> list:
        ox, oy = ORIGIN
        w, h = self.size
        return [Sym("gr_rect"), [Sym("start"), _f(ox), _f(oy)], [Sym("end"), _f(ox + w), _f(oy + h)],
                [Sym("stroke"), [Sym("width"), 0.05], [Sym("type"), Sym("default")]],
                [Sym("fill"), Sym("no")], [Sym("layer"), "Edge.Cuts"], [Sym("uuid"), _uid("outline")]]

    def _groups(self) -> list:
        out = []
        for inst in self.cd.design.blocks:
            refs = [r for r, p in self.placed.items() if p.instance == inst]
            if refs:
                out.append([Sym("group"), inst, [Sym("uuid"), _uid("group", inst)],
                            [Sym("members"), *[_uid("fp", r) for r in sorted(refs)]]])
        return out

    def build(self) -> list:
        if not self.placed:
            self.place()
        self.ref_pos = self._place_refs()
        tree = self._header()
        tree.append([Sym("net"), 0, ""])
        for name, i in self.net_ids.items():
            tree.append([Sym("net"), i, name])
        for ref in sorted(self.placed, key=_ref_key):
            tree.append(self._footprint(self.placed[ref]))
        tree.append(self._outline())
        tree += self._groups()
        tree.append([Sym("embedded_fonts"), Sym("no")])
        return tree

    def current_classes(self) -> dict[str, dict]:
        """{board net: {amps, width_mm, class}} for nets whose current (block `currents:`) needs a
        wider track than their pattern class gives (IPC-2221 outer layer, fab temperature rise)."""
        from hardforge.calc import trace
        cur = self.fab.get("current", {})
        rise, oz = cur.get("temp_rise_c", 10), self.fab.get("copper_oz", 1)
        out = {}
        for net, amps in sorted(getattr(self.cd, "net_currents", {}).items()):
            node = next(iter(self.board.nets[net].nodes), None) if net in self.board.nets else None
            kname = self.pin_net.get((node.ref, node.pin), net) if node else net
            need = math.ceil(trace.width(amps, rise, oz)["width_calc_mm"] / 0.05 - 1e-9) * 0.05
            have = self.fab["netclasses"][self.netclass_of(kname)]["track_width"]
            entry = {"amps": round(amps, 3), "need_mm": round(need, 2), "width_mm": round(max(need, have), 2),
                     "class": self.netclass_of(kname)}
            if need > have + 1e-9:
                entry["class"] = f"HF_I{need:.2f}"
            out[kname] = entry
        return out

    def hv_nets(self) -> dict[str, float]:
        """{board net: clearance mm} for nets on pins a block marks high_voltage (relay contacts, mains
        terminals). They get their own net class so routing, the ground pour and DRC keep that
        clearance from all other copper."""
        from hardforge.circuit.library import default_library
        lib = default_library()
        out: dict[str, float] = {}
        for h in getattr(self.cd, "hints", []):
            if h.rule != "high_voltage":
                continue
            clr = float(h.data.get("clearance_mm", 3.0))
            for item in h.data.get("parts", []):
                ref, _, pin = str(item).partition(".")
                if ref not in self.cd.parts or not pin:
                    continue
                pd = lib.part(self.cd.parts[ref].part).pin(pin)
                net = self.pin_net.get((ref, pd.number if pd else pin))
                if net:
                    out[net] = max(out.get(net, 0.0), clr)
        return out

    def _pad_board_xy(self, ref: str, pin: str) -> Optional[tuple[float, float]]:
        from hardforge.eda.pcb_preview import _rot
        p = self.placed.get(ref)
        fp = load_footprint(p.lib_id) if p else None
        pad = next((q for q in fp.pads if q.number == pin), None) if fp else None
        if pad is None:
            return None
        dx, dy = _rot(pad.at[0], pad.at[1], p.rot)
        return p.x + dx, p.y + dy

    def swap_pins(self) -> list[tuple[str, str, str]]:
        """Interchangeable pins (block hint `swappable`: the positions of a screw terminal) get the nets in the
        order the placed board needs: each permutation is scored by the summed distance from the pin to the
        nearest other pad of its net, and the shortest wins (a minimum matching has no crossings, so relay
        contacts no longer have to cross each other on the way to the terminal). Only a gain of more than 1 mm
        changes anything. Updates pin_net; returns the swaps as (ref, pin_a, pin_b) pairs applied in order."""
        from itertools import permutations
        from hardforge.circuit.library import default_library
        lib = default_library()
        done: list[tuple[str, str, str]] = []
        for h in getattr(self.cd, "hints", []):
            if h.rule != "swappable":
                continue
            pins: list[tuple[str, str]] = []
            for item in h.data.get("parts", []):
                ref, _, name = str(item).partition(".")
                if ref in self.cd.parts and name:
                    pd = lib.part(self.cd.parts[ref].part).pin(name)
                    pins.append((ref, pd.number if pd else name))
            if len({r for r, _ in pins}) != 1 or len(pins) < 2 or len(pins) > 6:
                continue
            ref = pins[0][0]
            nets = [self.pin_net.get(k) for k in pins]
            xy = [self._pad_board_xy(*k) for k in pins]
            if None in xy:
                continue
            far = {}
            for n in set(nets):
                far[n] = [q for (r, pn), nn in self.pin_net.items() if nn == n and n and r != ref
                          for q in [self._pad_board_xy(r, pn)] if q]

            def cost(order):
                return sum(min((math.dist(xy[i], q) for q in far.get(n) or []), default=0.0)
                           for i, n in enumerate(order) if n)
            base = cost(nets)
            best = min(set(permutations(nets)), key=lambda o: (round(cost(o), 3), o != tuple(nets)))
            if base - cost(best) <= 1.0:
                continue
            cur = list(nets)
            for i, want in enumerate(best):         # selection by swaps, recorded for the schematic
                if cur[i] == want:
                    continue
                j = next(k for k in range(i + 1, len(cur)) if cur[k] == want)
                cur[i], cur[j] = cur[j], cur[i]
                done.append((ref, pins[i][1], pins[j][1]))
            for k, n in zip(pins, cur):
                if n is None:
                    self.pin_net.pop(k, None)
                elif n.startswith("unconnected-("):     # KiCad names a no-connect net after its pin
                    name = next((x.name for x in lib.part(self.cd.parts[ref].part).pins if x.number == k[1]), k[1])
                    n = f"unconnected-({ref}-{name}-Pad{k[1]})"
                    self.pin_net[k] = n
                    if n not in self.net_ids:
                        self.net_ids = {m: i for i, m in enumerate(sorted(set(self.pin_net.values())), start=1)}
                else:
                    self.pin_net[k] = n
        if done:
            self.warnings.append("interchangeable pins reassigned to avoid crossings: "
                                 + ", ".join(f"{r}.{a}↔{b}" for r, a, b in done))
        return done

    def hv_width_cap(self, net: str, clr: float) -> Optional[float]:
        """Widest track (0.05 mm steps) whose round end, centred on a pad of `net`, keeps `clr` from every
        other pad of the same footprint. A 5.08 mm screw terminal with 2.6 mm pads and 3 mm clearance allows
        1.55 mm: a wider HV class could never connect to its own pads, so the router leaves the net open."""
        cap = None
        for (ref, pin), n in self.pin_net.items():
            if n != net or ref not in self.cd.parts:
                continue
            fp = load_footprint(self.cd.parts[ref].footprint)
            if fp is None:
                continue
            for p in (q for q in fp.pads if q.number == pin):
                for o in fp.pads:
                    if o.number == pin or self.pin_net.get((ref, o.number)) == net or o.kind == "connect":
                        continue
                    d = math.hypot(o.at[0] - p.at[0], o.at[1] - p.at[1]) - max(o.size) / 2
                    w = math.floor(2 * (d - clr) / 0.05 + 1e-9) * 0.05
                    cap = w if cap is None else min(cap, w)
        return None if cap is None else round(cap, 2)

    def project(self) -> dict:
        r = self.fab["rules"]
        classes = []
        cur = self.current_classes()
        base = self.fab["netclasses"]
        hv = self.hv_nets()
        for net, clr in hv.items():                 # an HV net's class carries its current width too
            w = max(cur[net]["width_mm"] if net in cur else 0.0, base["Default"]["track_width"])
            cap = self.hv_width_cap(net, clr)
            if cap is not None and w > cap + 1e-9:
                w = max(cap, base["Default"]["track_width"])
                note = (f"{net}: track narrowed to {w:.2f} mm so it can leave its pads with {clr:g} mm high-voltage "
                        f"clearance (current needs {cur[net]['need_mm'] if net in cur else 0:.2f} mm); for the full "
                        "current use a wider-pitch terminal (7.5 mm) or add copper by hand")
                if note not in self.warnings:
                    self.warnings.append(note)
            cur[net] = {**cur.get(net, {}), "class": f"HF_HV{clr:.2f}_W{w:.2f}", "width_mm": w}
        for cname in sorted({e["class"] for e in cur.values() if e["class"].startswith("HF_HV")}):
            clr, w = (float(x) for x in cname[5:].split("_W"))
            src = base.get("Power", base["Default"])
            classes.append({"name": cname, "track_width": w, "clearance": clr,
                            "via_diameter": src["via_diameter"], "via_drill": src["via_drill"],
                            "microvia_diameter": 0.3, "microvia_drill": 0.1, "diff_pair_width": 0.2,
                            "diff_pair_gap": 0.25, "diff_pair_via_gap": 0.25, "wire_width": 6,
                            "bus_width": 12, "line_style": 0, "pcb_color": "rgba(0, 0, 0, 0.000)",
                            "schematic_color": "rgba(0, 0, 0, 0.000)", "priority": 0})
        for cname in sorted({e["class"] for e in cur.values() if e["class"].startswith("HF_I")}):
            w = float(cname[4:])
            src = base.get("Power", base["Default"])
            classes.append({"name": cname, "track_width": w, "clearance": src["clearance"],
                            "via_diameter": src["via_diameter"], "via_drill": src["via_drill"],
                            "microvia_diameter": 0.3, "microvia_drill": 0.1, "diff_pair_width": 0.2,
                            "diff_pair_gap": 0.25, "diff_pair_via_gap": 0.25, "wire_width": 6,
                            "bus_width": 12, "line_style": 0, "pcb_color": "rgba(0, 0, 0, 0.000)",
                            "schematic_color": "rgba(0, 0, 0, 0.000)", "priority": 0})
        for name, nc in self.fab["netclasses"].items():
            classes.append({"name": name, "track_width": nc["track_width"], "clearance": nc["clearance"],
                            "via_diameter": nc["via_diameter"], "via_drill": nc["via_drill"],
                            "microvia_diameter": 0.3, "microvia_drill": 0.1, "diff_pair_width": 0.2,
                            "diff_pair_gap": 0.25, "diff_pair_via_gap": 0.25, "wire_width": 6,
                            "bus_width": 12, "line_style": 0, "pcb_color": "rgba(0, 0, 0, 0.000)",
                            "schematic_color": "rgba(0, 0, 0, 0.000)", "priority": 1 if name != "Default" else 2147483647})
        patterns = [{"netclass": e["class"], "pattern": net} for net, e in cur.items() if e["class"] not in base]
        patterns += [{"netclass": name, "pattern": pat}
                     for name, nc in self.fab["netclasses"].items() for pat in nc.get("patterns", [])]
        rules = {k: r[k] for k in ("min_clearance", "min_track_width", "min_via_diameter",
                                   "min_through_hole_diameter", "min_via_annular_width",
                                   "min_hole_clearance", "min_hole_to_hole", "min_copper_edge_clearance",
                                   "min_silk_clearance", "min_text_height", "min_text_thickness") if k in r}
        name = self.cd.design.name
        return {
            # every footprint is copied from the library when the board is written; the only differences are
            # our own (silkscreen cut at the outline, adapted pads), so KiCad's library-mismatch check is noise
            "board": {"design_settings": {"rules": rules, "defaults": {"board_outline_line_width": 0.05},
                                          "rule_severities": {"lib_footprint_mismatch": "ignore"}}},
            "net_settings": {"classes": classes, "netclass_patterns": patterns, "meta": {"version": 4}},
            "meta": {"filename": f"{name}.kicad_pro", "version": 3},
            "sheets": [[_sch_uid("sheet", name), "Root"]],
            "text_variables": {},
        }

    def dru(self) -> str:
        """Custom DRC rules. Pads of one footprint may sit at the fab's minimum clearance: a 0.5 mm
        pitch package (SOT-563, QFN) has 0.15 mm between its own pads, below the netclass clearance
        that tracks and other parts keep. Silkscreen keeps min_silk_to_pad from every pad."""
        r = self.fab["rules"]
        out = "(version 1)\n"
        if r.get("min_clearance"):
            out += (f'(rule "hf_footprint_pads"\n  (constraint clearance (min {r["min_clearance"]:g}mm))\n'
                    "  (condition \"A.Type == 'Pad' && B.Type == 'Pad' && A.Parent == B.Parent\"))\n")
        if r.get("min_hole_to_hole_same_net"):
            # thermal-via arrays inside one footprint's ground pad (ESP32-C3/C6 modules: 0.48 mm) sit below the
            # different-net hole spacing; drill web between same-net holes of one footprint uses the smaller limit
            out += ('(rule "hf_footprint_via_array"\n'
                    f'  (constraint hole_to_hole (min {r["min_hole_to_hole_same_net"]:g}mm))\n'
                    "  (condition \"A.Parent == B.Parent && A.Net == B.Net\"))\n")
        if r.get("min_silk_to_pad"):
            # legend kept off exposed copper (Sierra Circuits DFM: silkscreen-to-copper 6 mil); KiCad's own
            # silk checks do not measure it. A "(severity warning)" clause disables the rule in KiCad 9.0.
            out += (f'(rule "hf_silk_to_pad"\n  (layer "?.Silkscreen")\n'
                    f'  (constraint silk_clearance (min {r["min_silk_to_pad"]:g}mm))\n'
                    "  (condition \"B.Type == 'Pad'\"))\n")
        return out

    def netclass_of(self, net: str) -> str:
        for name, nc in self.fab["netclasses"].items():
            if any(fnmatch.fnmatchcase(net, p) for p in nc.get("patterns", [])):
                return name
        return "Default"

    def write(self, path: Path) -> PcbResult:
        if not self.placed:
            self.place()
        swaps = self.swap_pins()
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        tree = self.build()
        path.write_text(S.dumps(tree) + "\n", encoding="utf-8")
        pro = path.with_suffix(".kicad_pro")
        pro.write_text(json.dumps(self.project(), indent=2), encoding="utf-8")
        path.with_suffix(".kicad_dru").write_text(self.dru(), encoding="utf-8")
        w, h = self.size
        return PcbResult(path, pro, self.size, len(self.placed), len(self.net_ids), self.fits,
                         self.courtyard_area / (w * h), self.warnings, self.adaptations, self._placement_report(),
                         currents=self.current_classes(), hv=self.hv_nets(), swaps=swaps)


def _clip_segment(a, b, box):
    """Liang–Barsky: the part of segment a→b inside box (x0, y0, x1, y1), or None."""
    (x0, y0), (x1, y1) = a, b
    dx, dy = x1 - x0, y1 - y0
    t0, t1 = 0.0, 1.0
    for pv, qv in ((-dx, x0 - box[0]), (dx, box[2] - x0), (-dy, y0 - box[1]), (dy, box[3] - y0)):
        if abs(pv) < 1e-12:
            if qv < 0:
                return None
            continue
        t = qv / pv
        if pv < 0:
            t0 = max(t0, t)
        else:
            t1 = min(t1, t)
        if t0 > t1:
            return None
    if (t1 - t0) * math.hypot(dx, dy) < 0.05:          # a sliver is not worth plotting
        return None
    return (x0 + t0 * dx, y0 + t0 * dy), (x0 + t1 * dx, y0 + t1 * dy)


def _ref_key(ref: str):
    i = len(ref.rstrip("0123456789"))
    return ref[:i], int(ref[i:] or 0)


def write_pcb(compiled, path: Path, size: Optional[tuple[float, float]] = None,
              fab: str = "jlcpcb_2layer", pin_nets: Optional[dict] = None,
              placer: str = "pack", seeds=(1, 2, 3), iters: int = 60000,
              spec: Optional[dict] = None, inflate: Optional[dict] = None,
              prev: Optional[dict] = None, changed=()) -> PcbResult:
    """placer: pack | engine | eco (incremental from `prev`, re-placing `changed`)."""
    w = PcbWriter(compiled, size=size, fab=fab, pin_nets=pin_nets,
                  schematic_name=Path(path).with_suffix(".kicad_sch").name)
    moved = None
    if placer == "engine":
        w.place_engine(seeds=seeds, iters=iters, spec=spec, inflate=inflate)
    elif placer == "eco":
        moved = w.place_eco(prev or {}, changed, seeds=seeds, spec=spec)
    r = w.write(path)
    r.moved = moved
    return r


def board_positions(pcb: Path) -> dict:
    """{ref: (x, y, rot)} in board coordinates (origin = board top-left) of a written board."""
    from hardforge.eda.pcb_preview import read_board
    ox, oy = ORIGIN
    return {f["ref"]: (f["x"] - ox, f["y"] - oy, f["rot"]) for f in read_board(pcb)["footprints"]}
