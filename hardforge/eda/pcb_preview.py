"""Placement preview SVG straight from a .kicad_pcb: outline, courtyards coloured per
group (design block), pads, references and the ratsnest (minimum spanning tree per net).

KiCad's own SVG export shows copper and silk but no ratsnest; for judging a placement
the airwires and the block clusters are what matter, so we draw them ourselves.
Works for any KiCad 9 board, not only ours.
"""
from __future__ import annotations

import math
from html import escape
from pathlib import Path

from hardforge.eda import sexpr as S

PALETTE = ["#4e9af1", "#f28e2b", "#59a14f", "#e15759", "#b07aa1", "#edc948", "#76b7b2",
           "#ff9da7", "#9c755f", "#bab0ac"]


def _rot(x: float, y: float, deg: float) -> tuple[float, float]:
    if not deg:
        return x, y
    t = math.radians(deg)
    return x * math.cos(t) + y * math.sin(t), -x * math.sin(t) + y * math.cos(t)


def _xy(node, key):
    c = S.child(node, key)
    return (float(c[1]), float(c[2])) if c else None


def _mst(points: list[tuple[float, float]]) -> list[tuple[int, int]]:
    if len(points) < 2:
        return []
    inside, edges = {0}, []
    best = {i: (math.dist(points[0], points[i]), 0) for i in range(1, len(points))}
    while best:
        j = min(best, key=lambda k: best[k][0])
        edges.append((best[j][1], j))
        inside.add(j)
        del best[j]
        for k in best:
            d = math.dist(points[j], points[k])
            if d < best[k][0]:
                best[k] = (d, j)
    return edges


def read_board(pcb: Path) -> dict:
    tree = S.parse(Path(pcb).read_text(encoding="utf-8"))
    groups = {}
    for g in S.children(tree, "group"):
        members = S.child(g, "members") or []
        for m in members[1:]:
            groups[str(m)] = str(g[1])
    fps, edges = [], []
    for fp in S.children(tree, "footprint"):
        at = S.child(fp, "at")
        fx, fy, fr = float(at[1]), float(at[2]), float(at[3]) if len(at) > 3 else 0.0
        ref = next((str(p[2]) for p in S.children(fp, "property") if p[1] == "Reference"), "?")
        uid = str((S.child(fp, "uuid") or [None, ""])[1])
        pads = []
        for p in S.children(fp, "pad"):
            pat = S.child(p, "at")
            px, py = _rot(float(pat[1]), float(pat[2]), fr)
            size = S.child(p, "size")
            ang = float(pat[3]) if len(pat) > 3 else 0.0
            w, h = float(size[1]), float(size[2])
            if round(ang) % 180 == 90:        # board files store the absolute pad angle
                w, h = h, w
            net = S.child(p, "net")
            layers = [str(x) for x in (S.child(p, "layers") or [None])[1:]]
            pads.append({"x": fx + px, "y": fy + py, "w": w, "h": h, "shape": str(p[3]),
                         "net": str(net[-1]) if net and len(net) > 1 else "", "num": str(p[1]),
                         "front": any(l.startswith(("F.", "*")) for l in layers),
                         "tht": str(p[2]) == "thru_hole"})
        crt = []
        for kind in ("fp_line", "fp_rect", "fp_poly"):
            for g in S.children(fp, kind):
                if S.value(g, "layer") not in ("F.CrtYd", "B.CrtYd"):
                    continue
                if kind == "fp_poly":
                    pts = [(float(xy[1]), float(xy[2])) for xy in S.children(S.child(g, "pts"), "xy")]
                    segs = list(zip(pts, pts[1:] + pts[:1]))
                elif kind == "fp_rect":
                    (x0, y0), (x1, y1) = _xy(g, "start"), _xy(g, "end")
                    c = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
                    segs = list(zip(c, c[1:] + c[:1]))
                else:
                    segs = [(_xy(g, "start"), _xy(g, "end"))]
                for a, b in segs:
                    a, b = _rot(*a, fr), _rot(*b, fr)
                    crt.append((fx + a[0], fy + a[1], fx + b[0], fy + b[1]))
        fps.append({"ref": ref, "x": fx, "y": fy, "rot": fr, "lib": str(fp[1]),
                    "side": "B" if S.value(fp, "layer") == "B.Cu" else "F",
                    "group": groups.get(uid, ""), "pads": pads, "crt": crt})
    for kind in ("gr_rect", "gr_line"):
        for g in S.children(tree, kind):
            if S.value(g, "layer") != "Edge.Cuts":
                continue
            (x0, y0), (x1, y1) = _xy(g, "start"), _xy(g, "end")
            if kind == "gr_rect":
                edges += [(x0, y0, x1, y0), (x1, y0, x1, y1), (x1, y1, x0, y1), (x0, y1, x0, y0)]
            else:
                edges.append((x0, y0, x1, y1))
    copper = [l for l in (S.child(tree, "layers") or [])[1:]
              if isinstance(l, list) and len(l) > 2 and str(l[2]) in ("signal", "power", "mixed", "jumper")]
    return {"footprints": fps, "edges": edges, "copper_layers": len(copper)}


def board_bounds(pcb: Path, margin: float = 0.0) -> tuple[float, float, float, float]:
    """Bounding box of the outline and all courtyards (mm, page coordinates)."""
    b = read_board(pcb)
    xs = [v for e in b["edges"] for v in (e[0], e[2])] + [s[i] for f in b["footprints"] for s in f["crt"] for i in (0, 2)]
    ys = [v for e in b["edges"] for v in (e[1], e[3])] + [s[i] for f in b["footprints"] for s in f["crt"] for i in (1, 3)]
    return min(xs) - margin, min(ys) - margin, max(xs) + margin, max(ys) + margin


def preview_svg(pcb: Path, out: Path, px_per_mm: float = 14.0, title: str = "",
                marks: dict | None = None, routes: dict | None = None, keepouts: list | None = None) -> Path:
    """marks: {ref: note} — parts drawn with a red ring (reviewer findings)."""
    marks = marks or {}
    b = read_board(pcb)
    x0, y0, x1, y1 = board_bounds(pcb, margin=3.0)
    groups = sorted({f["group"] for f in b["footprints"] if f["group"]})
    color = {g: PALETTE[i % len(PALETTE)] for i, g in enumerate(groups)}
    k = px_per_mm
    W, H = (x1 - x0) * k, (y1 - y0) * k

    def X(v):
        return f"{(v - x0) * k:.1f}"

    def Y(v):
        return f"{(v - y0) * k:.1f}"

    o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W:.0f} {H + 28:.0f}" '
         f'font-family="ui-monospace,Menlo,monospace">',
         f'<rect width="{W:.0f}" height="{H + 28:.0f}" fill="#15191d"/>']
    if b["edges"]:
        ex = [v for e in b["edges"] for v in (e[0], e[2])]
        ey = [v for e in b["edges"] for v in (e[1], e[3])]
        o.append(f'<rect x="{X(min(ex))}" y="{Y(min(ey))}" width="{(max(ex) - min(ex)) * k:.1f}" '
                 f'height="{(max(ey) - min(ey)) * k:.1f}" fill="#1d3b2a"/>')
        for e in b["edges"]:
            o.append(f'<line x1="{X(e[0])}" y1="{Y(e[1])}" x2="{X(e[2])}" y2="{Y(e[3])}" stroke="#e8e3c8" stroke-width="2"/>')
    for f in b["footprints"]:
        c = color.get(f["group"], "#999")
        for s in f["crt"]:
            o.append(f'<line x1="{X(s[0])}" y1="{Y(s[1])}" x2="{X(s[2])}" y2="{Y(s[3])}" stroke="{c}" stroke-width="1.4"/>')
        for p in f["pads"]:
            fill = "#d4a84a" if p["front"] else "#6a8fb8"
            if p["shape"] in ("circle",):
                o.append(f'<circle cx="{X(p["x"])}" cy="{Y(p["y"])}" r="{p["w"] / 2 * k:.1f}" fill="{fill}"/>')
            else:
                rx = min(p["w"], p["h"]) * k * (0.5 if p["shape"] == "oval" else 0.15)
                o.append(f'<rect x="{X(p["x"] - p["w"] / 2)}" y="{Y(p["y"] - p["h"] / 2)}" width="{p["w"] * k:.1f}" '
                         f'height="{p["h"] * k:.1f}" rx="{rx:.1f}" fill="{fill}"/>')
    for kr in keepouts or []:
        o.append(f'<rect x="{X(kr[0])}" y="{Y(kr[1])}" width="{(kr[2] - kr[0]) * k:.1f}" height="{(kr[3] - kr[1]) * k:.1f}" '
                 f'fill="#ff4d4d" fill-opacity="0.08" stroke="#ff4d4d" stroke-dasharray="6 4" stroke-width="1"/>')
    for net, segs in (routes or {}).items():
        for path in segs:
            for layer in (1, 0):
                pts, run = [], []
                for (L, x, y) in path:
                    if L == layer:
                        run.append(f"{X(x)},{Y(y)}")
                    elif run:
                        pts.append(run)
                        run = []
                if run:
                    pts.append(run)
                col = "#c83434" if layer == 0 else "#4b7bd8"
                for r_ in pts:
                    if len(r_) > 1:
                        o.append(f'<polyline points="{" ".join(r_)}" fill="none" stroke="{col}" stroke-opacity="0.85" '
                                 f'stroke-width="{0.2 * k:.1f}" stroke-linejoin="round"><title>{escape(net)}</title></polyline>')
            for (L1, x1, y1), (L2, _, _) in zip(path, path[1:]):
                if L1 != L2:
                    o.append(f'<circle cx="{X(x1)}" cy="{Y(y1)}" r="{0.3 * k:.1f}" fill="#e8e3c8"/>')
    nets: dict[str, list] = {}
    for f in b["footprints"]:
        for p in f["pads"]:
            if p["net"] and not p["net"].startswith("unconnected-"):
                nets.setdefault(p["net"], []).append((p["x"], p["y"]))
    n_air = 0
    for name, pts in ({} if routes else nets).items():
        pts = list(dict.fromkeys(pts))
        for i, j in _mst(pts):
            n_air += 1
            o.append(f'<line x1="{X(pts[i][0])}" y1="{Y(pts[i][1])}" x2="{X(pts[j][0])}" y2="{Y(pts[j][1])}" '
                     f'stroke="#9fd3ff" stroke-opacity="0.45" stroke-width="1"><title>{escape(name)}</title></line>')
    for f in b["footprints"]:
        if f["ref"] in marks and f["crt"]:
            xs = [v for s_ in f["crt"] for v in (s_[0], s_[2])]
            ys = [v for s_ in f["crt"] for v in (s_[1], s_[3])]
            o.append(f'<rect x="{X(min(xs) - .6)}" y="{Y(min(ys) - .6)}" width="{(max(xs) - min(xs) + 1.2) * k:.1f}" '
                     f'height="{(max(ys) - min(ys) + 1.2) * k:.1f}" rx="6" fill="none" stroke="#ff4d4d" '
                     f'stroke-width="2.5"><title>{escape(marks[f["ref"]])}</title></rect>')
    for f in b["footprints"]:
        fs = 11 if len(f["pads"]) > 4 else 9
        o.append(f'<text x="{X(f["x"])}" y="{Y(f["y"])}" font-size="{fs}" fill="#fff" text-anchor="middle" '
                 f'dominant-baseline="central" paint-order="stroke" stroke="#15191d" stroke-width="3">{escape(f["ref"])}</text>')
    lx = 8.0
    for g in groups:
        o.append(f'<rect x="{lx:.0f}" y="{H + 9:.0f}" width="12" height="12" fill="{color[g]}"/>'
                 f'<text x="{lx + 16:.0f}" y="{H + 19:.0f}" font-size="12" fill="#ddd">{escape(g)}</text>')
        lx += 22 + 7.5 * len(g) + 10
    o.append(f'<text x="{W - 8:.0f}" y="{H + 19:.0f}" font-size="12" fill="#aaa" text-anchor="end">'
             f'{escape(title)} ratsnest: {n_air}</text>')
    o.append("</svg>")
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(o), encoding="utf-8")
    return out
