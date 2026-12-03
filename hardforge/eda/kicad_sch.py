"""KiCad 9 schematic writer (M1.2).

Compiled design -> .kicad_sch:
- symbols are embedded from the official KiCad libraries (``extends`` flattened),
- each block gets a framed region with its title; parts of a block sit together,
- every connected pin gets a short wire stub ending in a net label (signals) or a
  power symbol (power/ground nets); unused pins get no-connect flags,
- PWR_FLAGs are added for power nets that have no power_out driver (ERC clean).
Geometry is deterministic: the same design always produces the same file.
"""
from __future__ import annotations

import copy
import datetime as _dt
import uuid as _uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from hardforge.core.model import Net, PinType
from hardforge.eda import sexpr as S
from hardforge.eda.kicad_lib import _load_sym_lib, symbol_dir

Sym = S.Sym
GRID = 2.54
STUB = 2.54
FONT = 1.27
KICAD_SCH_VERSION = "20250114"
_NS = _uuid.UUID("6b1d6c55-0a7e-4c1b-9a63-6f1e0d8b7a01")


def _uid(*parts: str) -> str:
    return str(_uuid.uuid5(_NS, "/".join(parts)))


def _snap(v: float, g: float = GRID) -> float:
    return round(round(v / g) * g, 4)


def _f(v: float) -> Sym:
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return Sym("0" if s in ("-0", "") else s)


# ---------------------------------------------------------------- lib symbols
def _flatten(lib: str, name: str, root: Optional[Path] = None) -> list:
    """Embedded lib symbol "Lib:Name" with extends resolved (KiCad requires flat copies)."""
    root = root or symbol_dir()
    syms = _load_sym_lib(str(root / f"{lib}.kicad_sym"))
    raw = copy.deepcopy(syms[name])
    parent = S.value(raw, "extends")
    if parent:
        base = copy.deepcopy(syms[parent])
        while S.value(base, "extends"):
            base = copy.deepcopy(syms[S.value(base, "extends")])
        child_props = {str(c[1]): c for c in raw[2:] if isinstance(c, list) and S.head(c) == "property"}
        merged = {str(c[1]): c for c in base[2:] if isinstance(c, list) and S.head(c) == "property"}
        merged.update(child_props)
        props = list(merged.values())
        body = [c for c in base[2:] if not (isinstance(c, list) and S.head(c) in ("property", "extends"))]
        for c in body:
            if S.head(c) == "symbol":
                c[1] = name + str(c[1])[len(str(base[1])):]
        raw = [Sym("symbol"), name, *[c for c in base[2:] if isinstance(c, list) and
                                     S.head(c) in ("pin_numbers", "pin_names", "exclude_from_sim",
                                                   "in_bom", "on_board", "power")], *props,
               *[c for c in body if S.head(c) not in ("pin_numbers", "pin_names", "exclude_from_sim",
                                                       "in_bom", "on_board", "power")]]
    raw[1] = f"{lib}:{name}"
    return raw


@dataclass
class _Pin:
    number: str
    name: str
    type: PinType
    unit: int
    x: float          # connection point, schematic orientation (y down), relative to symbol origin
    y: float
    out: tuple[int, int]   # outward unit vector (schematic coords)
    hidden: bool


@dataclass
class _SymGeom:
    pins: list[_Pin]
    bbox: tuple[float, float, float, float]      # schematic coords relative to origin
    props: dict[str, list]
    units: int


def _geom(flat: list) -> _SymGeom:
    pins: list[_Pin] = []
    xs, ys = [0.0], [0.0]
    units = 1
    for sub in S.children(flat, "symbol"):
        parts = str(sub[1]).rsplit("_", 2)
        unit = int(parts[1]) if len(parts) == 3 and parts[1].isdigit() else 0
        style = parts[2] if len(parts) == 3 else "1"
        if style not in ("0", "1"):
            continue
        units = max(units, unit)
        for g in sub[2:]:
            if not isinstance(g, list):
                continue
            h = S.head(g)
            if h == "rectangle":
                for k in ("start", "end"):
                    c = S.child(g, k)
                    xs.append(float(c[1]))
                    ys.append(-float(c[2]))
            elif h in ("polyline", "bezier"):
                for xy in S.children(S.child(g, "pts") or [], "xy"):
                    xs.append(float(xy[1]))
                    ys.append(-float(xy[2]))
            elif h == "circle":
                c, r = S.child(g, "center"), float(S.value(g, "radius", "0"))
                xs += [float(c[1]) - r, float(c[1]) + r]
                ys += [-float(c[2]) - r, -float(c[2]) + r]
            elif h == "arc":
                for k in ("start", "mid", "end"):
                    c = S.child(g, k)
                    xs.append(float(c[1]))
                    ys.append(-float(c[2]))
            elif h == "pin":
                at = S.child(g, "at")
                px, py, ang = float(at[1]), float(at[2]), int(float(at[3]) if len(at) > 3 else 0)
                ln = float(S.value(g, "length", "0") or 0)
                d = {0: (1, 0), 90: (0, -1), 180: (-1, 0), 270: (0, 1)}[ang % 360]  # schematic coords
                hidden = S.value(g, "hide") == "yes" or any(str(x) == "hide" for x in g)
                pins.append(_Pin(S.value(g, "number"), str(S.child(g, "name")[1]),
                                 PinType.parse(str(g[1])), unit, px, -py, (-d[0], -d[1]), hidden))
                xs += [px, px + d[0] * ln]
                ys += [-py, -py + d[1] * ln]
    props = {str(p[1]): p for p in S.children(flat, "property")}
    return _SymGeom(pins, (min(xs), min(ys), max(xs), max(ys)), props, units)


# ------------------------------------------------------------------- writer
@dataclass
class _Placed:
    ref: str
    lib_id: str
    unit: int
    x: float
    y: float
    geom: _SymGeom


@dataclass
class SchematicResult:
    path: Path
    sheet: str
    symbols: int
    labels: int
    power_symbols: int
    no_connects: int
    pwr_flags: int
    warnings: list[str] = field(default_factory=list)


_POWER_LIB = {"GND", "+3V3", "+5V", "+12V", "+24V", "VBUS", "+BATT", "+3.3V", "+1V8", "+2V5", "VCC"}
_PAPERS = [("A4", 297, 210), ("A3", 420, 297), ("A2", 594, 420), ("A1", 841, 594)]


def _label_len(text: str) -> float:
    return len(text) * FONT * 0.75 + 2.0


class SchematicWriter:
    def __init__(self, compiled, title: str = "", sym_root: Optional[Path] = None,
                 symbol_source: Optional[dict[str, list]] = None, block_titles: Optional[dict[str, str]] = None):
        self.cd = compiled
        self.board = compiled.board
        self.title = title or compiled.design.name
        self.sym_root = sym_root or symbol_dir()
        self.symbol_source = symbol_source or {}       # lib_id -> already-flat embedded symbol
        self.block_titles = block_titles or {}
        self.root_uuid = _uid("sheet", compiled.design.name)
        self.items: list = []
        self.lib_symbols: dict[str, list] = {}
        self.geoms: dict[str, _SymGeom] = {}
        self.warnings: list[str] = []
        self.pin_net: dict[tuple[str, str], Net] = {}
        for net in self.board.nets.values():
            for n in net.nodes:
                self.pin_net[(n.ref, n.pin)] = net
        self.nc = set(compiled.no_connects)
        self.counts = dict(labels=0, power=0, nc=0, flags=0, symbols=0)
        self._pwr_idx = 0

    # -------------------------------------------------------------- helpers
    def _lib(self, lib_id: str) -> _SymGeom:
        if lib_id not in self.geoms:
            if lib_id in self.symbol_source:
                flat = copy.deepcopy(self.symbol_source[lib_id])
                flat[1] = lib_id
            else:
                lib, name = lib_id.split(":", 1)
                flat = _flatten(lib, name, self.sym_root)
            self.lib_symbols[lib_id] = flat
            self.geoms[lib_id] = _geom(flat)
        return self.geoms[lib_id]

    def _net_label(self, net: Net) -> str:
        s = net.name.lstrip("/")
        return s.replace("/", "_")

    @staticmethod
    def _is_power_net(net: Net) -> bool:
        return net.is_ground or net.is_power

    def _symbol_extent(self, lib_id: str, ref: str, unit: int) -> tuple[float, float, float, float]:
        """bbox including stubs + labels, relative to origin."""
        g = self._lib(lib_id)
        x0, y0, x1, y1 = g.bbox
        for p in g.pins:
            if p.unit not in (0, unit):
                continue
            net = self.pin_net.get((ref, p.number))
            ext = STUB + (_label_len(self._net_label(net)) if net and not self._is_power_net(net) else 6.0)
            ex, ey = p.x + p.out[0] * ext, p.y + p.out[1] * ext
            x0, x1, y0, y1 = min(x0, ex), max(x1, ex), min(y0, ey), max(y1, ey)
        # visible Reference / Value text (value text is the longest: use the real value)
        pi = self.cd.parts.get(ref)
        for name in ("Reference", "Value"):
            lp = g.props.get(name)
            if lp is None or S.child(lp, "hide") is not None:
                continue
            at = S.child(lp, "at")
            tx, ty = float(at[1]), -float(at[2])
            text = ref if name == "Reference" else (pi.value if pi else str(lp[2]))
            tw = len(text) * FONT * 0.8
            eff = S.child(lp, "effects")
            just = [str(j) for j in (S.child(eff, "justify") or [])[1:]] if eff else []
            if float(at[3] if len(at) > 3 else 0) in (90, 270):
                y0, y1 = min(y0, ty - tw / 2), max(y1, ty + tw / 2)
                x0, x1 = min(x0, tx - 1), max(x1, tx + 1)
                continue
            lo = tx if "left" in just else tx - tw if "right" in just else tx - tw / 2
            x0, x1 = min(x0, lo), max(x1, lo + tw)
            y0, y1 = min(y0, ty - 1.5), max(y1, ty + 1.5)
        return x0 - 2, y0 - 3, x1 + 2, y1 + 3

    # -------------------------------------------------------------- layout
    def _layout(self) -> tuple[list[_Placed], list[tuple[str, str, tuple[float, float, float, float]]], str, float, float]:
        blocks: dict[str, list] = {}
        for pi in self.cd.parts.values():
            blocks.setdefault(pi.instance, []).append(pi)
        order = list(self.cd.design.blocks) + [b for b in blocks if b not in self.cd.design.blocks]
        groups = []
        for inst in order:
            parts = sorted(blocks.get(inst, []), key=lambda p: (-len(self._lib(p.symbol).pins), p.ref))
            if not parts:
                continue
            cells = []
            for pi in parts:
                g = self._lib(pi.symbol)
                for unit in range(1, g.units + 1):
                    cells.append((pi, unit, self._symbol_extent(pi.symbol, pi.ref, unit)))
            groups.append((inst, cells))

        gap, pad, head = 5.08, 5.08, 7.62
        boxes = []     # (inst, cells_with_offsets, w, h)
        for inst, cells in groups:
            # row width grows with the block's content so big blocks stay roughly 3:2, not a tall column
            area = sum((c[2][2] - c[2][0] + gap) * (c[2][3] - c[2][1] + gap) for c in cells)
            widest = max(c[2][2] - c[2][0] for c in cells)
            max_row = max(120.0, widest, (area * 1.5) ** 0.5 * 1.15)
            # cells packed bottom-left (largest first, as sorted): small parts fill the space
            # beside a tall IC instead of starting a new row under it
            cboxes = [((pi, unit, ext), None, ext[2] - ext[0], ext[3] - ext[1]) for pi, unit, ext in cells]
            cpos = self._skyline(cboxes, 0.0, 0.0, max_row, gap=gap)
            placed = [(pi, unit, cx - ext[0], cy - ext[1]) for (pi, unit, ext), _, cx, cy, _, _ in cpos]
            w = max(cx + cw for _, _, cx, _, cw, _ in cpos)
            hgt = max(cy + ch for _, _, _, cy, _, ch in cpos)
            title_w = len(self._block_title(inst)) * 1.75 + 6
            boxes.append((inst, placed, max(w + 2 * pad, title_w), hgt + 2 * pad + head))

        n_flags = sum(1 for n in self.board.nets.values() if self._needs_flag(n))
        if n_flags:
            longest = max([len(self._net_label(n)) for n in self.board.nets.values() if self._needs_flag(n)] + [3])
            boxes.append(("__flags__", [], n_flags * 12.7 + 7.62, 22.86 + longest * FONT * 0.8))
        for paper, pw, ph in _PAPERS:
            margin, top = 20.0, 25.0
            usable = pw - 2 * margin
            if max(b[2] for b in boxes) > usable:
                continue
            title_block = ("__title__", [], pw - 10 - 182, ph - 10 - 46, 182, 46)   # KiCad title block
            # reading order first; if that does not fit, tallest blocks first (denser)
            for order in (boxes, sorted(boxes, key=lambda b: (-b[3], -b[2]))):
                pos = self._skyline(order, margin, top, pw - margin, obstacles=[title_block])
                bottom = max(by + h for _, _, _, by, _, h in pos)
                if bottom <= ph - 15:
                    break
            if bottom <= ph - 15:
                break
        else:
            self.warnings.append(f"schematic does not fit on {paper} (bottom {bottom:.0f} mm > {ph - 15:.0f} mm); "
                                 "split it into hierarchical sheets")
        out, frames = [], []
        self._flags_at = (25.4, 25.4)
        for inst, placed, bx, by, w, h in pos:
            if inst == "__flags__":
                self._flags_at = (_snap(bx + 7.62), _snap(by + h - 12.7))
                continue
            frames.append((inst, self.cd.design.blocks[inst].block if inst in self.cd.design.blocks else "",
                           (bx, by, bx + w, by + h)))
            for pi, unit, ox, oy in placed:
                out.append(_Placed(pi.ref, pi.symbol, unit, _snap(bx + pad + ox),
                                   _snap(by + pad + head + oy), self._lib(pi.symbol)))
        return out, frames, paper, pw, ph

    @staticmethod
    def _skyline(boxes, x_min: float, y_top: float, x_max: float, gap: float = 7.62, obstacles=()):
        """Bottom-left packing in reading order: each block goes to the highest free spot
        (ties -> leftmost) that overlaps nothing placed so far. Deterministic."""
        placed = list(obstacles)

        def hits(x, y, w, h):
            return any(px < x + w + gap and x < px + pw_ + gap and py < y + h + gap and y < py + ph_ + gap
                       for _, _, px, py, pw_, ph_ in placed)

        for inst, cells, w, h in boxes:
            xs = sorted({x_min, *[px + pw_ + gap for _, _, px, _, pw_, _ in placed]})
            ys = sorted({y_top, *[py + ph_ + gap for _, _, _, py, _, ph_ in placed]})
            best = None
            for y in ys:
                for x in xs:
                    if x + w <= x_max + 1e-6 and not hits(x, y, w, h):
                        best = (x, y)
                        break
                if best:
                    break
            if best is None:
                best = (x_min, max(py + ph_ + gap for _, _, _, py, _, ph_ in placed))
            placed.append((inst, cells, _snap(best[0]), _snap(best[1]), w, h))
        return placed[len(obstacles):]

    # -------------------------------------------------------------- emit
    def _text_effects(self, size=FONT, justify: Optional[list[str]] = None, hide=False) -> list:
        e = [Sym("effects"), [Sym("font"), [Sym("size"), _f(size), _f(size)]]]
        if justify:
            e.append([Sym("justify"), *map(Sym, justify)])
        if hide:
            e.append([Sym("hide"), Sym("yes")])
        return e

    @staticmethod
    def _fp_excluded_from_bom(lib_id: str) -> bool:
        """Mirror the footprint's BOM attribute (solder jumpers, test points) so that
        schematic and board agree (KiCad parity check)."""
        from hardforge.eda.kicad_lib import load_footprint
        fp = load_footprint(lib_id) if lib_id else None
        return bool(fp and "exclude_from_bom" in fp.attrs)

    def _emit_symbol(self, p: _Placed) -> None:
        pi = self.cd.parts[p.ref]
        comp = self.board.components.get(p.ref)
        g = p.geom
        sid = _uid("sym", p.ref, str(p.unit))
        values = {"Reference": p.ref, "Value": pi.value, "Footprint": pi.footprint}
        node = [Sym("symbol"), [Sym("lib_id"), p.lib_id], [Sym("at"), _f(p.x), _f(p.y), _f(0)],
                [Sym("unit"), p.unit], [Sym("exclude_from_sim"), Sym("no")],
                [Sym("in_bom"), Sym("no" if self._fp_excluded_from_bom(pi.footprint) else "yes")],
                [Sym("on_board"), Sym("yes")], [Sym("dnp"), Sym("no")], [Sym("uuid"), sid]]
        for name, lp in g.props.items():
            if name.startswith("ki_"):            # library-only (keywords, footprint filters): KiCad keeps them
                continue                          # in lib_symbols; on an instance KiCad 10 wants them on the footprint
            val = values.get(name, str(lp[2]))
            at = S.child(lp, "at") or [None, 0, 0, 0]
            prop = [Sym("property"), name, val,
                    [Sym("at"), _f(p.x + float(at[1])), _f(p.y - float(at[2])), _f(float(at[3]) if len(at) > 3 else 0)]]
            eff = S.child(lp, "effects")
            hide = S.child(lp, "hide")
            if eff is not None:
                prop.append(copy.deepcopy(eff))
            if hide is not None:
                prop.append(copy.deepcopy(hide))
            node.append(prop)
        extra = {}
        if comp is not None:
            extra.update({k: v for k, v in comp.fields.items() if v})
        if pi.part in getattr(self, "_mpn", {}):
            extra.setdefault("MPN", self._mpn[pi.part])
        for k, v in extra.items():
            if k in g.props:
                continue
            node.append([Sym("property"), k, v, [Sym("at"), _f(p.x), _f(p.y), _f(0)],
                         self._text_effects(hide=True)])
        for pin in g.pins:
            if pin.unit in (0, p.unit):
                node.append([Sym("pin"), pin.number, [Sym("uuid"), _uid("pin", p.ref, pin.number, str(pin.unit))]])
        node.append([Sym("instances"), [Sym("project"), self.cd.design.name,
                     [Sym("path"), f"/{self.root_uuid}", [Sym("reference"), p.ref], [Sym("unit"), p.unit]]]])
        self.items.append(node)
        self.counts["symbols"] += 1

    def _wire(self, x1, y1, x2, y2, key: str) -> None:
        self.items.append([Sym("wire"), [Sym("pts"), [Sym("xy"), _f(x1), _f(y1)], [Sym("xy"), _f(x2), _f(y2)]],
                           [Sym("stroke"), [Sym("width"), _f(0)], [Sym("type"), Sym("default")]],
                           [Sym("uuid"), _uid("wire", key)]])

    def _power_symbol(self, net: Net, x: float, y: float, out: tuple[int, int], key: str,
                      lib_override: Optional[str] = None) -> None:
        name = self._net_label(net)
        if lib_override:
            lib_id = lib_override
        elif net.is_ground:
            lib_id = "power:GND"
        elif name in _POWER_LIB:
            lib_id = f"power:{name}"
        else:
            lib_id = "power:VCC"
        g = self._lib(lib_id)
        body_down = g.bbox[3] > -g.bbox[1]          # symbol body extends below its pin
        if body_down:
            rot = {(0, 1): 0, (1, 0): 90, (0, -1): 180, (-1, 0): 270}[out]
        else:
            rot = {(0, -1): 0, (-1, 0): 90, (0, 1): 180, (1, 0): 270}[out]
        self._pwr_idx += 1
        ref = f"#PWR{self._pwr_idx:03d}" if lib_id != "power:PWR_FLAG" else f"#FLG{self._pwr_idx:03d}"
        value = "PWR_FLAG" if lib_id == "power:PWR_FLAG" else name
        sid = _uid("pwr", key)
        node = [Sym("symbol"), [Sym("lib_id"), lib_id], [Sym("at"), _f(x), _f(y), _f(rot)], [Sym("unit"), 1],
                [Sym("exclude_from_sim"), Sym("no")], [Sym("in_bom"), Sym("yes")], [Sym("on_board"), Sym("yes")],
                [Sym("dnp"), Sym("no")], [Sym("uuid"), sid]]
        for pname, lp in g.props.items():
            val = {"Reference": ref, "Value": value}.get(pname, str(lp[2]))
            at = S.child(lp, "at") or [None, 0, 0, 0]
            dx, dy = float(at[1]), -float(at[2])
            if rot == 180:
                dx, dy = -dx, -dy
            elif rot in (90, 270):
                dx, dy = (dy, -dx) if rot == 90 else (-dy, dx)
            prop = [Sym("property"), pname, val, [Sym("at"), _f(x + dx), _f(y + dy), _f(0)]]
            eff = S.child(lp, "effects")
            if eff is not None:
                prop.append(copy.deepcopy(eff))
            if S.child(lp, "hide") is not None or pname == "Reference":
                prop.append([Sym("hide"), Sym("yes")])
            node.append(prop)
        node.append([Sym("pin"), "1", [Sym("uuid"), _uid("pwrpin", key)]])
        node.append([Sym("instances"), [Sym("project"), self.cd.design.name,
                     [Sym("path"), f"/{self.root_uuid}", [Sym("reference"), ref], [Sym("unit"), 1]]]])
        self.items.append(node)
        self.counts["flags" if lib_id == "power:PWR_FLAG" else "power"] += 1

    def _label(self, text: str, x: float, y: float, out: tuple[int, int], key: str) -> None:
        ang, just = {(1, 0): (0, ["left", "bottom"]), (-1, 0): (180, ["right", "bottom"]),
                     (0, -1): (90, ["left", "bottom"]), (0, 1): (270, ["right", "bottom"])}[out]
        self.items.append([Sym("label"), text, [Sym("at"), _f(x), _f(y), _f(ang)],
                           [Sym("fields_autoplaced"), Sym("yes")], self._text_effects(justify=just),
                           [Sym("uuid"), _uid("label", key)]])
        self.counts["labels"] += 1

    def _no_connect(self, x: float, y: float, key: str) -> None:
        self.items.append([Sym("no_connect"), [Sym("at"), _f(x), _f(y)], [Sym("uuid"), _uid("nc", key)]])
        self.counts["nc"] += 1

    def _connect_pins(self, p: _Placed) -> None:
        seen: dict[tuple[float, float], str] = {}
        pending: list = []
        for pin in p.geom.pins:
            if pin.unit not in (0, p.unit):
                continue
            px, py = round(p.x + pin.x, 4), round(p.y + pin.y, 4)
            net = self.pin_net.get((p.ref, pin.number))
            key = f"{p.ref}.{pin.number}"
            if (px, py) in seen:                         # stacked pins share one connection
                other = seen[(px, py)]
                if (net.name if net else None) != other:
                    self.warnings.append(f"{key}: overlapping pins on different nets ({other} / {net and net.name})")
                continue
            seen[(px, py)] = net.name if net else None
            if net is None or len(net.nodes) == 1:
                if net is not None and key not in self.nc and pin.type != PinType.NO_CONNECT:
                    self.warnings.append(f"{key}: single-pin net {net.name}; marked no-connect")
                if not pin.hidden:
                    self._no_connect(px, py, key)
                continue
            pending.append((pin, px, py, net, key))
        self._emit_connections(pending)

    def _power_dir_ok(self, net: Net, out: tuple[int, int]) -> bool:
        return out == ((0, 1) if net.is_ground else (0, -1))

    def _emit_connections(self, pending: list) -> None:
        # pins on the same edge (same outward dir + same line), ordered along the edge
        edges: dict[tuple, list] = {}
        for it in pending:
            pin, px, py = it[0], it[1], it[2]
            line = py if pin.out[0] == 0 else px
            edges.setdefault((pin.out, line), []).append(it)
        for (out, _), items in edges.items():
            items.sort(key=lambda it: it[1] if out[0] == 0 else it[2])
            i = 0
            while i < len(items):
                pin, px, py, net, key = items[i]
                j = i + 1
                if self._is_power_net(net) and self._power_dir_ok(net, out):
                    while j < len(items) and items[j][3].name == net.name:
                        j += 1
                run = items[i:j]
                ends = []
                for rp, rx, ry, rnet, rkey in run:
                    ex, ey = rx + out[0] * STUB, ry + out[1] * STUB
                    self._wire(rx, ry, ex, ey, rkey)
                    ends.append((ex, ey, rkey))
                for a, b in zip(ends, ends[1:]):               # bus along the stub ends
                    self._wire(a[0], a[1], b[0], b[1], f"bus/{a[2]}")
                for e in ends[1:-1]:
                    self._junction(e[0], e[1], e[2])
                ex, ey = ends[0][0], ends[0][1]
                if self._is_power_net(net) and self._power_dir_ok(net, out):
                    self._power_symbol(net, ex, ey, out, key)
                elif self._is_power_net(net):
                    self._global_label(self._net_label(net), ex, ey, out, key)
                else:
                    self._label(self._net_label(net), ex, ey, out, key)
                i = j

    def _junction(self, x: float, y: float, key: str) -> None:
        self.items.append([Sym("junction"), [Sym("at"), _f(x), _f(y)], [Sym("diameter"), _f(0)],
                           [Sym("color"), 0, 0, 0, 0], [Sym("uuid"), _uid("junction", key)]])

    def _global_label(self, text: str, x: float, y: float, out: tuple[int, int], key: str) -> None:
        ang, just = {(1, 0): (0, "left"), (-1, 0): (180, "right"),
                     (0, -1): (90, "left"), (0, 1): (270, "right")}[out]
        self.items.append([Sym("global_label"), text, [Sym("shape"), Sym("passive")],
                           [Sym("at"), _f(x), _f(y), _f(ang)], [Sym("fields_autoplaced"), Sym("yes")],
                           self._text_effects(justify=[just]), [Sym("uuid"), _uid("glabel", key)],
                           [Sym("property"), "Intersheetrefs", "${INTERSHEET_REFS}",
                            [Sym("at"), _f(x), _f(y), _f(0)], self._text_effects(justify=[just], hide=True)]])
        self.counts["labels"] += 1

    @staticmethod
    def _needs_flag(net: Net) -> bool:
        """A PWR_FLAG is needed where a power input pin has no driver. Nets that already
        contain a power output (driver) or a plain output (PWR_FLAG would conflict) are left alone."""
        types = {n.type for n in net.nodes}
        if SchematicWriter._is_power_net(net):
            types.add(PinType.POWER_IN)        # KiCad 9 power symbols are power inputs themselves
        return (len(net.nodes) > 1 and PinType.POWER_IN in types
                and not types & {PinType.POWER_OUT, PinType.OUTPUT})

    def _pwr_flags(self, x0: float, y0: float) -> None:
        x = x0
        for net in self.board.nets.values():
            if not self._needs_flag(net):
                continue
            key = f"flag/{net.name}"
            self._wire(x, y0, x, y0 + 5.08, key)
            if net.is_ground:
                self._power_symbol(net, x, y0 + 5.08, (0, 1), key + "/sym")
                self._power_symbol(net, x, y0, (0, -1), key + "/flag", "power:PWR_FLAG")
            elif self._is_power_net(net):
                self._power_symbol(net, x, y0, (0, -1), key + "/sym")
                self._power_symbol(net, x, y0 + 5.08, (0, 1), key + "/flag", "power:PWR_FLAG")
            else:
                self._label(self._net_label(net), x, y0, (0, -1), key + "/label")
                self._power_symbol(net, x, y0 + 5.08, (0, 1), key + "/flag", "power:PWR_FLAG")
            x += 12.7

    def _block_title(self, inst: str) -> str:
        if inst in self.block_titles:
            return self.block_titles[inst]
        block = self.cd.design.blocks[inst].block if inst in self.cd.design.blocks else ""
        try:
            from hardforge.circuit.library import default_library
            title = default_library().block(block).title or block
        except Exception:
            title = block
        title = title.split(" (")[0]          # details stay in the block description
        return f"{inst} · {title}"

    def _frame(self, inst: str, block: str, box) -> None:
        x0, y0, x1, y1 = box
        self.items.append([Sym("rectangle"), [Sym("start"), _f(x0), _f(y0)], [Sym("end"), _f(x1), _f(y1)],
                           [Sym("stroke"), [Sym("width"), _f(0.15)], [Sym("type"), Sym("dash")]],
                           [Sym("fill"), [Sym("type"), Sym("none")]], [Sym("uuid"), _uid("frame", inst)]])
        self.items.append([Sym("text"), self._block_title(inst), [Sym("exclude_from_sim"), Sym("no")],
                           [Sym("at"), _f(x0 + 2.54), _f(y0 + 4.5), _f(0)],
                           [Sym("effects"), [Sym("font"), [Sym("size"), _f(2), _f(2)], [Sym("bold"), Sym("yes")]],
                            [Sym("justify"), Sym("left"), Sym("bottom")]],
                           [Sym("uuid"), _uid("frametitle", inst)]])

    # --------------------------------------------------------------- write
    def build(self) -> list:
        from hardforge.circuit.library import default_library
        lib = default_library()
        self._mpn = {k: p.mpn for k, p in lib.parts.items() if p.mpn}
        placed, frames, paper, pw, ph = self._layout()
        for inst, block, box in frames:
            self._frame(inst, block, box)
        for p in placed:
            self._emit_symbol(p)
            self._connect_pins(p)
        self._pwr_flags(*self._flags_at)
        self._lib("power:PWR_FLAG")
        today = _dt.date.today().isoformat()
        tree = [Sym("kicad_sch"), [Sym("version"), Sym(KICAD_SCH_VERSION)], [Sym("generator"), "hardforge"],
                [Sym("generator_version"), "0.2"], [Sym("uuid"), self.root_uuid], [Sym("paper"), paper],
                [Sym("title_block"), [Sym("title"), self.title], [Sym("date"), today],
                 [Sym("rev"), "A"], [Sym("company"), "HardForge"],
                 *self._comments(self.cd.design.description or "")],
                [Sym("lib_symbols"), *[self.lib_symbols[k] for k in sorted(self.lib_symbols)]],
                *self.items,
                [Sym("sheet_instances"), [Sym("path"), "/", [Sym("page"), "1"]]],
                [Sym("embedded_fonts"), Sym("no")]]
        return tree

    @staticmethod
    def _comments(text: str, width: int = 78) -> list:
        """Title block comment lines (KiCad has 9; the box fits ~78 characters each)."""
        words, lines, cur = text.split(), [], ""
        for w in words:
            if len(cur) + len(w) + 1 > width:
                lines.append(cur)
                cur = w
            else:
                cur = f"{cur} {w}".strip()
        if cur:
            lines.append(cur)
        return [[Sym("comment"), i + 1, ln] for i, ln in enumerate(lines[:4])]

    def write(self, path: Path) -> SchematicResult:
        tree = self.build()
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(S.dumps(tree) + "\n", encoding="utf-8")
        return SchematicResult(path, paper_of(tree), self.counts["symbols"],
                               self.counts["labels"], self.counts["power"], self.counts["nc"],
                               self.counts["flags"], self.warnings)


def paper_of(tree: list) -> str:
    c = S.child(tree, "paper")
    return str(c[1]) if c else ""


def write_schematic(compiled, path: Path | str, title: str = "") -> SchematicResult:
    return SchematicWriter(compiled, title).write(Path(path))
