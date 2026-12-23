"""Official KiCad library reader (.kicad_sym / .kicad_mod) and catalog validation.

M1.1: every part in the catalog is checked against the official KiCad symbol and
footprint libraries, so pin numbers/names/types used by the compiler and the
schematic writer are never invented.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Optional

from hardforge.core.model import PinType
from hardforge.eda import sexpr as S
from hardforge.eda.checks import Finding

_DEFAULT_ROOTS = [Path("/usr/share/kicad"), Path("/usr/local/share/kicad"),
                  Path("/Applications/KiCad/KiCad.app/Contents/SharedSupport"),
                  Path("C:/Program Files/KiCad/10.0/share/kicad"), Path("C:/Program Files/KiCad/9.0/share/kicad")]


def symbol_dir() -> Optional[Path]:
    for env in ("HARDFORGE_KICAD_SYMBOLS", "KICAD9_SYMBOL_DIR", "KICAD10_SYMBOL_DIR"):
        if os.environ.get(env) and Path(os.environ[env]).is_dir():
            return Path(os.environ[env])
    return next((r / "symbols" for r in _DEFAULT_ROOTS if (r / "symbols").is_dir()), None)


def footprint_dir() -> Optional[Path]:
    for env in ("HARDFORGE_KICAD_FOOTPRINTS", "KICAD9_FOOTPRINT_DIR", "KICAD10_FOOTPRINT_DIR"):
        if os.environ.get(env) and Path(os.environ[env]).is_dir():
            return Path(os.environ[env])
    return next((r / "footprints" for r in _DEFAULT_ROOTS if (r / "footprints").is_dir()), None)


# ------------------------------------------------------------------ symbols
@dataclass
class SymPin:
    number: str
    name: str
    type: PinType
    unit: int = 0
    hidden: bool = False
    at: tuple[float, float, float] = (0.0, 0.0, 0.0)
    length: float = 0.0


@dataclass
class Symbol:
    lib: str
    name: str
    pins: list[SymPin]
    properties: dict[str, str] = field(default_factory=dict)
    extends: str = ""
    units: int = 1

    @property
    def lib_id(self) -> str:
        return f"{self.lib}:{self.name}"

    def by_number(self) -> dict[str, list[SymPin]]:
        out: dict[str, list[SymPin]] = {}
        for p in self.pins:
            out.setdefault(p.number, []).append(p)
        return out


def _pins_of(sym: list) -> list[SymPin]:
    pins: list[SymPin] = []
    for sub in [sym, *S.children(sym, "symbol")]:
        unit = 0
        if sub is not sym:
            # sub-symbol names look like "<Name>_<unit>_<style>"
            parts = str(sub[1]).rsplit("_", 2)
            if len(parts) == 3 and parts[1].isdigit():
                unit = int(parts[1])
                if parts[2] not in ("0", "1"):      # skip De Morgan alternates
                    continue
        for p in S.children(sub, "pin"):
            at = S.child(p, "at") or []
            hidden = any(str(x) == "hide" for x in p) or S.value(p, "hide") == "yes"
            pins.append(SymPin(
                number=S.value(p, "number"),
                name=str(S.child(p, "name")[1]) if S.child(p, "name") else "",
                type=PinType.parse(str(p[1]) if len(p) > 1 else ""),
                unit=unit, hidden=hidden,
                at=tuple(float(x) for x in at[1:4]) + (0.0,) * (3 - len(at[1:4])),
                length=float(S.value(p, "length", "0") or 0)))
    return pins


@lru_cache(maxsize=64)
def _load_sym_lib(path: str) -> dict[str, list]:
    tree = S.parse(Path(path).read_text(encoding="utf-8"))
    return {str(s[1]): s for s in S.children(tree, "symbol")}


def load_symbol(lib_id: str, root: Optional[Path] = None) -> Optional[Symbol]:
    root = root or symbol_dir()
    if root is None or ":" not in lib_id:
        return None
    lib, name = lib_id.split(":", 1)
    f = root / f"{lib}.kicad_sym"
    if not f.exists():
        return None
    syms = _load_sym_lib(str(f))
    raw = syms.get(name)
    if raw is None:
        return None
    props = {str(p[1]): str(p[2]) for p in S.children(raw, "property") if len(p) > 2}
    base = raw
    extends = S.value(raw, "extends")
    seen = {name}
    while S.value(base, "extends"):
        parent = S.value(base, "extends")
        if parent in seen or parent not in syms:
            break
        seen.add(parent)
        base = syms[parent]
    pins = _pins_of(base)
    units = max([p.unit for p in pins] + [1])
    return Symbol(lib, name, pins, props, extends, units)


# --------------------------------------------------------------- footprints
@dataclass
class Pad:
    number: str
    kind: str                       # smd | thru_hole | np_thru_hole | connect
    shape: str
    at: tuple[float, float, float]
    size: tuple[float, float]
    layers: list[str]


@dataclass
class Footprint:
    lib: str
    name: str
    pads: list[Pad]
    courtyard: Optional[tuple[float, float, float, float]]   # xmin, ymin, xmax, ymax (mm)
    attrs: list[str] = field(default_factory=list)
    courtyard_segments: list[tuple[float, float, float, float]] = field(default_factory=list)
    body: Optional[tuple[float, float, float, float]] = None   # F.Fab bbox (component body)
    keepouts: list[tuple[float, float, float, float]] = field(default_factory=list)  # zones no footprint may enter

    @property
    def tht_pads(self) -> set[str]:
        """Pad numbers that need through-hole soldering (thermal vias under an SMD pad excluded)."""
        smd = {p.number for p in self.pads if p.kind == "smd"}
        return {p.number for p in self.pads if p.kind == "thru_hole" and p.number not in smd}

    @property
    def mount(self) -> str:
        if not self.tht_pads:
            return "SMD"
        return "THT" if not any(p.kind == "smd" for p in self.pads) else "SMD+THT"

    @property
    def lib_id(self) -> str:
        return f"{self.lib}:{self.name}"

    @property
    def pad_numbers(self) -> set[str]:
        return {p.number for p in self.pads if p.number and p.kind != "np_thru_hole"}


def _bbox_add(bb, x, y):
    if bb is None:
        return [x, y, x, y]
    bb[0], bb[1] = min(bb[0], x), min(bb[1], y)
    bb[2], bb[3] = max(bb[2], x), max(bb[3], y)
    return bb


def _xy(e, name):
    c = S.child(e, name)
    return (float(c[1]), float(c[2])) if c else None


def arc_points(a, m, b, n: int = 16) -> list[tuple[float, float]]:
    """Points along the arc start a → through m → end b (a straight segment if the three are collinear)."""
    import math
    ax, ay = a; mx, my = m; bx, by = b
    d = 2 * (ax * (my - by) + mx * (by - ay) + bx * (ay - my))
    if abs(d) < 1e-9:
        return [a, b]
    ux = ((ax * ax + ay * ay) * (my - by) + (mx * mx + my * my) * (by - ay) + (bx * bx + by * by) * (ay - my)) / d
    uy = ((ax * ax + ay * ay) * (bx - mx) + (mx * mx + my * my) * (ax - bx) + (bx * bx + by * by) * (mx - ax)) / d
    r = math.hypot(ax - ux, ay - uy)
    t0, tm, t1 = (math.atan2(y - uy, x - ux) for x, y in (a, m, b))
    ccw = (tm - t0) % (2 * math.pi) < (t1 - t0) % (2 * math.pi)       # m lies on the a→b sweep going ccw
    sweep = (t1 - t0) % (2 * math.pi) if ccw else -((t0 - t1) % (2 * math.pi))
    return [(ux + r * math.cos(t0 + sweep * i / n), uy + r * math.sin(t0 + sweep * i / n)) for i in range(n + 1)]


def load_footprint(lib_id: str, root: Optional[Path] = None) -> Optional[Footprint]:
    root = root or footprint_dir()
    if root is None or ":" not in lib_id:
        return None
    lib, name = lib_id.split(":", 1)
    f = root / f"{lib}.pretty" / f"{name}.kicad_mod"
    if not f.exists():
        return None
    tree = S.parse(f.read_text(encoding="utf-8"))
    pads = []
    for p in S.children(tree, "pad"):
        at = S.child(p, "at") or [None, 0, 0]
        size = S.child(p, "size") or [None, 0, 0]
        layers = S.child(p, "layers") or [None]
        pads.append(Pad(str(p[1]), str(p[2]), str(p[3]),
                        (float(at[1]), float(at[2]), float(at[3]) if len(at) > 3 else 0.0),
                        (float(size[1]), float(size[2])), [str(x) for x in layers[1:]]))
    bb, fab, segs = None, None, []
    for kind in ("fp_line", "fp_rect", "fp_poly", "fp_circle", "fp_arc"):
        for g in S.children(tree, kind):
            layer = S.value(g, "layer")
            if layer == "F.Fab" and kind in ("fp_line", "fp_rect", "fp_poly"):
                pts = ([_xy(g, "start"), _xy(g, "end")] if kind != "fp_poly" else
                       [(float(xy[1]), float(xy[2])) for xy in S.children(S.child(g, "pts") or [], "xy")])
                for xy in pts:
                    if xy:
                        fab = _bbox_add(fab, *xy)
            elif layer == "F.Fab" and kind == "fp_arc":     # round bodies (coin-cell holders) are drawn with arcs
                for xy in arc_points(_xy(g, "start"), _xy(g, "mid"), _xy(g, "end")):
                    fab = _bbox_add(fab, *xy)
            elif layer == "F.Fab" and kind == "fp_circle":
                c, e = _xy(g, "center"), _xy(g, "end")
                r = ((c[0] - e[0]) ** 2 + (c[1] - e[1]) ** 2) ** 0.5
                fab = _bbox_add(_bbox_add(fab, c[0] - r, c[1] - r), c[0] + r, c[1] + r)
            if layer != "F.CrtYd":
                continue
            if kind == "fp_poly":
                pts = [(float(xy[1]), float(xy[2])) for xy in S.children(S.child(g, "pts") or [], "xy")]
                for a, b in zip(pts, pts[1:] + pts[:1]):
                    segs.append((*a, *b))
                for xy in pts:
                    bb = _bbox_add(bb, *xy)
            elif kind == "fp_arc":                  # e.g. a coin-cell holder's round courtyard
                pts = arc_points(_xy(g, "start"), _xy(g, "mid"), _xy(g, "end"))
                for a, b in zip(pts, pts[1:]):
                    segs.append((*a, *b))
                for xy in pts:
                    bb = _bbox_add(bb, *xy)
            elif kind == "fp_circle":
                c, e = _xy(g, "center"), _xy(g, "end")
                r = ((c[0] - e[0]) ** 2 + (c[1] - e[1]) ** 2) ** 0.5
                bb = _bbox_add(_bbox_add(bb, c[0] - r, c[1] - r), c[0] + r, c[1] + r)
            else:
                a, b = _xy(g, "start"), _xy(g, "end")
                if kind == "fp_line":
                    segs.append((*a, *b))
                else:
                    segs += [(a[0], a[1], b[0], a[1]), (b[0], a[1], b[0], b[1]),
                             (b[0], b[1], a[0], b[1]), (a[0], b[1], a[0], a[1])]
                for xy in (a, b):
                    bb = _bbox_add(bb, *xy)
    attr = S.child(tree, "attr")
    keep = []
    for z in S.children(tree, "zone"):        # rule areas such as an antenna keep-out (Raytac MDBT50Q)
        ko = S.child(z, "keepout")
        if not ko or not any(isinstance(c, list) and c[:2] == ["footprints", "not_allowed"] for c in ko):
            continue
        pts = [(float(xy[1]), float(xy[2])) for poly in S.children(z, "polygon")
               for xy in S.children(S.child(poly, "pts") or [], "xy")]
        if pts:
            keep.append((min(x for x, _ in pts), min(y for _, y in pts), max(x for x, _ in pts), max(y for _, y in pts)))
    return Footprint(lib, name, pads, tuple(bb) if bb else None,
                     [str(x) for x in attr[1:]] if attr else [], segs, tuple(fab) if fab else None, keep)


# ------------------------------------------------------------- validation
def _norm_name(n: str) -> str:
    """KiCad overbar '~{RESET}' -> 'nRESET' (active-low stays distinct); '~' (unnamed) -> ''."""
    import re
    n = n.strip()
    if n in ("~", ""):
        return ""
    n = re.sub(r"~\{([^}]*)\}", lambda m: "n" + m.group(1), n)
    return n.replace("{", "").replace("}", "")


_COMPATIBLE = {
    # catalog type -> official types we accept without a finding
    PinType.BIDIR: {PinType.BIDIR, PinType.INPUT, PinType.OUTPUT},
    PinType.PASSIVE: {PinType.PASSIVE, PinType.UNSPECIFIED},
}


def validate_part(part, sym_root: Optional[Path] = None,
                  fp_root: Optional[Path] = None) -> list[Finding]:
    """Compare one catalog PartDef against the official libraries."""
    out: list[Finding] = []
    key = part.key
    sym = load_symbol(part.symbol, sym_root)
    if sym is None:
        out.append(Finding("error", "MISSING_SYMBOL",
                           f"{key}: symbol '{part.symbol}' is not in the official library", [key]))
    else:
        official = sym.by_number()
        for p in part.pins:
            got = official.get(p.number)
            if not got:
                out.append(Finding("error", "PIN_MISMATCH",
                                   f"{key}: pin {p.number} ({p.name}) is not in the symbol", [key]))
                continue
            names = {_norm_name(g.name) for g in got}
            mine = _norm_name(p.name)
            base, _, idx = mine.rpartition("_")
            if mine in names:
                pass
            elif names == {""}:
                # official pin is unnamed: the catalog name is a functional alias that nothing here can check.
                # On a part with more than two pins a wrong one is a dead board (the relay's coil once sat on
                # its contacts), so the entry must say where its names come from.
                checked = getattr(part, "pins_source", "") or len(part.pins) <= 2 or mine in ("", _norm_name(p.number))
                out.append(Finding("info" if checked else "error", "PIN_ALIAS" if checked else "PIN_UNVERIFIED",
                                   f"{key}: pin {p.number} unnamed in the official symbol; alias '{p.name}'", [key],
                                   suggestion="" if checked else "check the datasheet's pin drawing, then add pins_source"))
            elif idx.isdigit() and base in names and sum(
                    _norm_name(g.name) == base for g in sym.pins) > 1:
                pass        # 'VDD_2' disambiguates a repeated official name 'VDD'
            else:
                out.append(Finding("error", "PIN_MISMATCH",
                                   f"{key}: pin {p.number} is named '{p.name}', official: "
                                   f"{'/'.join(sorted(names)) or '~'}", [key],
                                   suggestion=f"parts.yaml: '{p.number} {sorted(names)[0] or '~'}'"))
            types = {g.type for g in got}
            stacked = len(got) > 1 or sum(_norm_name(g.name) == _norm_name(got[0].name)
                                          for g in sym.pins) > 1
            if stacked and PinType.PASSIVE in types:
                types = types | {p.type}    # KiCad stacks repeated power pins as hidden passive
            if p.type not in types and not (types & _COMPATIBLE.get(p.type, set())):
                out.append(Finding("warning", "PIN_TYPE_MISMATCH",
                                   f"{key}: pin {p.number} tipi {p.type.value}, resmi: "
                                   f"{'/'.join(sorted(t.value for t in types))}", [key]))
        missing = sorted(set(official) - {p.number for p in part.pins}, key=_numkey)
        if missing:
            out.append(Finding("error", "PIN_MISMATCH",
                               f"{key}: pins missing from the catalog: {', '.join(missing[:12])}"
                               f"{' …' if len(missing) > 12 else ''}", [key]))
    fp = load_footprint(part.footprint, fp_root)
    if fp is None:
        out.append(Finding("error", "MISSING_FOOTPRINT",
                           f"{key}: footprint '{part.footprint}' is not in the official library", [key]))
    elif sym is not None:
        sym_nums = set(sym.by_number())
        no_pad = sorted(sym_nums - fp.pad_numbers, key=_numkey)
        extra = sorted(fp.pad_numbers - sym_nums, key=_numkey)
        if no_pad:
            out.append(Finding("error", "PAD_MISMATCH",
                               f"{key}: symbol pins without a footprint pad: {', '.join(no_pad[:12])}", [key]))
        if extra:
            out.append(Finding("warning", "PAD_MISMATCH",
                               f"{key}: footprintte sembolde olmayan pad: {', '.join(extra[:12])}", [key]))
    return out


def _numkey(n: str):
    return (0, int(n), "") if n.isdigit() else (1, 0, n)


def validate_library(lib, sym_root: Optional[Path] = None,
                     fp_root: Optional[Path] = None) -> dict[str, list[Finding]]:
    return {k: validate_part(p, sym_root, fp_root) for k, p in lib.parts.items()}


def official_pin_lines(lib_id: str, sym_root: Optional[Path] = None) -> list[str]:
    """Catalog-format pin lines ('<num> <name> <type>') generated from the official symbol."""
    sym = load_symbol(lib_id, sym_root)
    if sym is None:
        return []
    out = []
    for num in sorted(sym.by_number(), key=_numkey):
        p = sym.by_number()[num][0]
        out.append(f"{num} {_norm_name(p.name) or '~'} {p.type.value}")
    return out
