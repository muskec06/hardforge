"""SVG previews drawn from HardForge's own geometry data (not from KiCad plots),
so what is shown is exactly what the placement engine will use.

Colors are CSS custom properties (with fallbacks) so the SVG follows the host page theme.
"""
from __future__ import annotations

from html import escape

from hardforge.eda.kicad_lib import Footprint


def _pad_shape(p, cls: str) -> str:
    w, h = p.size
    x, y, rot = p.at
    if p.shape == "circle":
        el = f'<circle cx="0" cy="0" r="{w / 2:.3f}" class="{cls}"/>'
    else:
        rx = {"oval": min(w, h) / 2, "roundrect": min(w, h) * 0.25}.get(p.shape, 0.0)
        el = (f'<rect x="{-w / 2:.3f}" y="{-h / 2:.3f}" width="{w:.3f}" height="{h:.3f}" '
              f'rx="{rx:.3f}" class="{cls}"/>')
    hole = ""
    if p.kind in ("thru_hole", "np_thru_hole"):
        hole = f'<circle cx="0" cy="0" r="{min(w, h) * 0.3:.3f}" class="hole"/>'
    # KiCad angles are counter-clockwise on screen; SVG rotate() is clockwise (y down)
    return f'<g transform="translate({x:.3f} {y:.3f}) rotate({-rot:.1f})">{el}{hole}</g>'


def footprint_svg(fp: Footprint, px_per_mm: float = 14.0, max_px: float = 300.0,
                  label_pads: bool = True) -> str:
    """Pads (pin 1 highlighted), courtyard and a mm scale bar."""
    xs, ys = [], []
    for p in fp.pads:
        r = max(p.size) / 2
        xs += [p.at[0] - r, p.at[0] + r]
        ys += [p.at[1] - r, p.at[1] + r]
    if fp.courtyard:
        xs += [fp.courtyard[0], fp.courtyard[2]]
        ys += [fp.courtyard[1], fp.courtyard[3]]
    m = 1.0
    x0, y0, x1, y1 = min(xs) - m, min(ys) - m, max(xs) + m, max(ys) + m + 1.6   # room for scale bar
    w, h = x1 - x0, y1 - y0
    scale = min(px_per_mm, max_px / max(w, h))
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{x0:.2f} {y0:.2f} {w:.2f} {h:.2f}" '
           f'width="{w * scale:.0f}" height="{h * scale:.0f}" role="img" '
           f'aria-label="{escape(fp.name)} footprint">',
           '<style>.pad{fill:var(--pad,#c8902d)}.pad1{fill:var(--pad1,#c2410c)}'
           '.hole{fill:var(--hole,#fff)}.crt{fill:none;stroke:var(--crt,#888);stroke-width:.05;'
           'stroke-dasharray:.25 .2}.num{fill:var(--padtext,#1b1b1b);font:600 .7px sans-serif;'
           'text-anchor:middle;dominant-baseline:central}.fab{fill:var(--fab,rgba(255,255,255,.06));stroke:var(--fabline,#7a9a88);stroke-width:.08}.bar{stroke:var(--ink,#444);stroke-width:.08}'
           '.lbl{fill:var(--ink,#444);font:.6px sans-serif}</style>']
    if fp.body:
        bx0, by0, bx1, by1 = fp.body
        out.append(f'<rect class="fab" x="{bx0}" y="{by0}" width="{bx1 - bx0:.3f}" height="{by1 - by0:.3f}"/>')
    if fp.courtyard_segments:
        d = "".join(f"M{a:.3f} {b:.3f}L{c:.3f} {e:.3f}" for a, b, c, e in fp.courtyard_segments)
        out.append(f'<path class="crt" d="{d}"/>')
    first = sorted({p.number for p in fp.pads if p.number},
                   key=lambda n: (0, int(n)) if n.isdigit() else (1, n))
    pin1 = "1" if "1" in first else (first[0] if first else "")
    for p in fp.pads:
        out.append(_pad_shape(p, "pad1" if p.number == pin1 else "pad"))
    if label_pads:
        for p in fp.pads:
            fs = min(min(p.size) * 0.7, 0.7)
            if p.number and fs >= 0.35:
                out.append(f'<text class="num" x="{p.at[0]:.3f}" y="{p.at[1]:.3f}" '
                           f'style="font-size:{fs:.2f}px">{escape(p.number)}</text>')
    bar = 1.0 if w < 8 else 5.0
    by = y1 - 0.8
    out.append(f'<line class="bar" x1="{x0 + m}" y1="{by}" x2="{x0 + m + bar}" y2="{by}"/>'
               f'<text class="lbl" x="{x0 + m + bar + 0.3}" y="{by + 0.2}">{bar:g} mm</text>')
    out.append("</svg>")
    return "".join(out)
