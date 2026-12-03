"""PlacementSpec: the placement rules of a design as one versioned JSON document.

The placement engine consumes only this document. Every rule says where it came from:

  block:<instance>  verified library block (blocks/*.yaml `placement:`)  — trusted
  derived           deterministic analysis of the netlist (decoupling, diff pairs, nets)
  llm               proposed by the AI architect                         — must validate
  user              written by the user                                 — must validate

`validate()` checks every rule against the compiled netlist and the official library,
so a hallucinated pin, a capacitor bound to the wrong pin or an edge rule on a
non-connector is caught before placement. LLM rules that fail are dropped with a
finding; block/derived rules that fail are bugs (errors).
"""
from __future__ import annotations

import difflib
import json
import math
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Optional

from hardforge.circuit.library import default_library
from hardforge.core.model import PinType

SPEC_VERSION = 1
RULE_TYPES = {"near", "hot_loop", "noisy", "edge", "ui", "diff_pair", "keepout", "fixed",
              "apart", "relative", "region", "heat", "thermal", "height"}
# placement is the engine's job: an AI-proposed rule may not carry coordinates or angles
COORD_KEYS = ("x", "y", "at", "pos", "rot", "rots", "angle")
TRUSTED_COORDS = ("user", "mechanical", "block:")   # block: library-authored (mounting holes in corners)
EDGES = ("top", "right", "bottom", "left")
_GND = re.compile(r"^(/.*/)?(A|D|P)?GND\w*$|^VSS\w*$", re.I)
_DIFF = [(re.compile(r"(.*?)(DP|D\+|_P)$", re.I), re.compile(r"(.*?)(DN|D-|_N)$", re.I)),
         (re.compile(r"(.*?)(CANH)$", re.I), re.compile(r"(.*?)(CANL)$", re.I))]


@dataclass
class Finding:
    severity: str            # error | warning | info
    code: str
    rule: str                # rule id or ""
    message: str
    fix: Optional[str] = None    # what to change so the rule validates (for the AI architect)


def _sugg(x, options, n=3) -> Optional[str]:
    if x is None:
        return None
    m = difflib.get_close_matches(str(x), [str(o) for o in options], n=n, cutoff=0.5)
    return f"did you mean: {', '.join(m)}?" if m else None


def roles(compiled) -> dict[str, str]:
    """Block-role names an AI may use instead of reference designators: 'buck.CHF' → 'C3'.
    Designators are renumbered when the schematic changes; roles are stable."""
    return {f"{p.instance}.{p.key}": ref for ref, p in compiled.parts.items()}


def resolve_roles(rule: dict, compiled) -> dict:
    """Replace block-role names by designators in part/parts/target.ref (unknown names stay,
    so validation reports them with suggestions)."""
    rm = roles(compiled)
    fix = lambda x: rm.get(x, x) if isinstance(x, str) else x
    r = dict(rule)
    if "part" in r:
        r["part"] = fix(r["part"])
    if "parts" in r:
        r["parts"] = [fix(x) for x in r["parts"]]
    if isinstance(r.get("target"), dict):
        r["target"] = {**r["target"], "ref": fix(r["target"].get("ref"))}
    return r


def _sizes(compiled) -> dict:
    """ref → (w, h, along-edge extent) of the placement rect, from the real footprints."""
    from hardforge.place.engine import build_geometry
    out = {}
    for g in build_geometry(compiled, {}):
        w, h = g.rect[2] - g.rect[0], g.rect[3] - g.rect[1]
        out[g.ref] = (w, h, g)
    return out


def edge_extent(g) -> float:
    """Length an edge part occupies along its edge, keep-out wings included (an RF module's
    antenna keep-out can take a whole board side)."""
    rs = [g.rect] + list(g.keepouts)
    if g.out_dir in ("+y", "-y"):
        return max(r[2] for r in rs) - min(r[0] for r in rs)
    return max(r[3] for r in rs) - min(r[1] for r in rs)




def region_rect(rule: dict, board: dict) -> Optional[tuple]:
    if rule.get("rect"):
        return tuple(float(v) for v in rule["rect"])
    f = rule.get("frac")
    if f and board.get("w") and board.get("h"):
        return (f[0] * board["w"], f[1] * board["h"], f[2] * board["w"], f[3] * board["h"])
    return None


def is_ground(net: str) -> bool:
    return bool(_GND.match(net.rsplit("/", 1)[-1] if net.startswith("/") else net))


def _pin_type(t) -> str:
    return getattr(t, "value", str(t))


# ---------------------------------------------------------------- build
def build_spec(compiled, size: Optional[tuple[float, float]] = None) -> dict:
    """Spec from the compiled design: block rules + derived rules + nets."""
    lib = default_library()
    board = compiled.board
    design = compiled.design
    bi = getattr(design, "board", None)
    pin_net = {(pr.ref, pr.pin): n for n, net in board.nets.items() for pr in net.nodes}
    nets_of = {}
    for (ref, pin), n in pin_net.items():
        nets_of.setdefault(ref, set()).add(n)

    def pin_num(ref, ident):
        if ref not in compiled.parts:
            return None
        pd = lib.part(compiled.parts[ref].part).pin(str(ident))
        return pd.number if pd else None

    edge_parts = [h.data.get("part") for h in compiled.hints if h.rule == "edge"]
    rules: list[dict] = []

    def add(rule: dict) -> None:
        rule["id"] = f"r{len(rules) + 1}"
        rules.append(rule)

    # 1) block rules
    for h in compiled.hints:
        d, src = h.data, f"block:{h.instance}"
        if h.rule in ("near", "edge_near"):
            to = str(d.get("to", ""))
            target = None
            if "." in to:
                ref, _, pin = to.partition(".")
                target = {"ref": ref, "pin": pin_num(ref, pin) or pin}
            elif to in design.blocks:
                cands = [r for r in edge_parts if compiled.parts.get(r) and compiled.parts[r].instance == to]
                cands = cands or [r for r, p in compiled.parts.items() if p.instance == to]
                target = {"ref": cands[0]} if cands else None
            elif to == "peer":                     # the pin of another block on one of this part's signal nets
                me = d.get("part")
                inst = compiled.parts[me].instance if me in compiled.parts else None
                mine = {n for (r, _), n in pin_net.items() if r == me and not is_ground(n)}
                peers = sorted((r, p) for (r, p), n in pin_net.items() if n in mine and r in compiled.parts
                               and compiled.parts[r].instance != inst)
                target = {"ref": peers[0][0], "pin": peers[0][1]} if peers else None
            elif to == "connector":
                # the connector pin on one of this part's signal nets: an ESD part must sit by the pin
                # its discharge arrives on, not just somewhere near a long terminal block
                mine = {n for n in nets_of.get(d.get("part"), set()) if not is_ground(n)}
                cands = [r for r in edge_parts if r != d.get("part") and nets_of.get(r, set()) & mine]
                target = None
                if cands:
                    pins = sorted(p for (r, p), n in pin_net.items() if r == cands[0] and n in mine)
                    target = {"ref": cands[0], **({"pin": pins[0]} if pins else {})}
                else:
                    # no connector on the line: a local TVS guarding an IC (e.g. a motor driver's VM),
                    # so it sits by the IC pin it protects
                    ics = sorted((r, p) for (r, p), n in pin_net.items() if n in mine and r != d.get("part")
                                 and r.startswith("U"))
                    target = {"ref": ics[0][0], "pin": ics[0][1]} if ics else None
            if target is None:
                add({"type": "near", "part": d.get("part"), "target": None, "source": src,
                     "why": f"unresolved target '{to}'"})
                continue
            add({"type": "near", "part": d.get("part"), "target": target,
                 "dmax": float(d.get("max_mm", 10.0 if h.rule == "edge_near" else 5.0)), "weight": 1.0,
                 **({"facing": True} if d.get("facing") and target.get("pin") else {}),
                 "source": src, "why": f"{h.rule} {d.get('part')}→{to}"})
        elif h.rule in ("hot_loop", "ui"):
            add({"type": h.rule, "parts": list(d.get("parts", [])), "source": src})
        elif h.rule == "noisy":
            add({"type": "noisy", "parts": list(d.get("parts", [])), "net": d.get("net", ""),
                 "antenna_mm": 10.0, "module_mm": 5.0, "source": src})
        elif h.rule == "thermal":                  # a heat source (regulator, inductor)
            add({"type": "heat", "part": d.get("part"), "copper_mm2": d.get("copper_mm2"), "source": src})
        elif h.rule == "thermal_isolate":          # a heat-sensitive part (temperature sensor, crystal)
            add({"type": "thermal", "part": d.get("part"), "dmin": float(d.get("min_mm", THERMAL_MM)),
                 "source": src})
        elif h.rule == "fixed":                    # mechanical parts (mounting holes) pinned to a corner
            add({"type": "fixed", "part": d.get("part"), "corner": d.get("corner", "tl"),
                 "inset": float(d.get("inset", 4.0)), "source": src})
        elif h.rule == "edge":
            side = (bi.edges.get(f"{h.instance}.{compiled.parts[d['part']].key}") or bi.edges.get(h.instance)) \
                if bi and d.get("part") in compiled.parts else None
            add({"type": "edge", "part": d.get("part"), "side": side, "source": src})

    # 2) derived: decoupling capacitors not covered by a block rule
    covered = {r["part"] for r in rules if r["type"] == "near"}
    for c in derive_decoupling(compiled, pin_net):
        if c["part"] in covered:
            continue
        add({**c, "source": "derived"})
    # 3) derived: differential pairs by net name
    for p, n in derive_diff_pairs(board.nets):
        add({"type": "diff_pair", "nets": [p, n], "source": "derived", "why": "net name pattern"})

    expand_thermal(rules, compiled)
    nets = []
    for name in sorted(board.nets):
        kind = "ground" if is_ground(name) else "power" if name.startswith("+") or name.upper().startswith(("VBUS", "VBAT", "VIN")) else "signal"
        nets.append({"name": name, "kind": kind, "plane": kind == "ground",
                     "weight": 0.15 if kind == "ground" else 0.5 if kind == "power" else 1.0})
    diff = {n for r in rules if r["type"] == "diff_pair" for n in r["nets"]}
    for n in nets:
        if n["name"] in diff:
            n["weight"] = 3.0
    return {"version": SPEC_VERSION, "design": design.name,
            "board": {"w": size[0] if size else (bi.size[0] if bi and bi.size else None),
                      "h": size[1] if size else (bi.size[1] if bi and bi.size else None),
                      "layers": bi.layers if bi else 2, "sides": bi.sides if bi else 1,
                      "fab": bi.fab if bi else "jlcpcb_2layer", "keepouts": []},
            "nets": nets, "rules": rules}


THERMAL_MM = 10.0     # default distance of a heat-sensitive part from every heat source


def expand_thermal(rules: list[dict], compiled) -> None:
    """A `thermal` rule (part X is heat-sensitive) becomes one `apart` rule per heat source
    (`heat` rules: block hints on regulators/inductors) of another block. Ids of the new
    rules derive from the thermal rule's id; already expanded rules are skipped."""
    heat = [r["part"] for r in rules if r.get("type") == "heat" and not r.get("_invalid")]
    inst = {ref: p.instance for ref, p in compiled.parts.items()}
    for r in list(rules):
        if r.get("type") != "thermal" or r.get("_expanded") or r.get("_invalid") \
                or r.get("part") not in compiled.parts:
            continue
        r["_expanded"] = True
        srcs = [h for h in heat if h != r.get("part") and inst.get(h) != inst.get(r.get("part"))]
        r["heat_sources"] = srcs
        for k, h in enumerate(srcs):
            rules.append({"type": "apart", "parts": [r["part"], h], "dmin": float(r.get("dmin", THERMAL_MM)),
                          "source": r.get("source", ""), "id": f"{r.get('id', 't')}.{k + 1}",
                          "why": f"thermal: {r['part']} away from heat source {h}"})


def derive_decoupling(compiled, pin_net: dict) -> list[dict]:
    """A 2-pin capacitor between a power net and ground decouples an IC power pin on that
    net. Prefer the IC in the same block; 100 nF-class → 2 mm, bulk → 5 mm."""
    lib = default_library()
    pins_on: dict[str, list[tuple[str, str, str]]] = {}
    for (ref, pin), n in pin_net.items():
        pd = lib.part(compiled.parts[ref].part).pin(pin) if ref in compiled.parts else None
        if pd is not None and _pin_type(pd.type) == "power_in" and not ref.startswith(("C", "R", "L", "D", "#")):
            pins_on.setdefault(n, []).append((ref, pin, pd.name))
    out = []
    used: dict[tuple[str, str], int] = {}
    caps = sorted(r for r, p in compiled.parts.items() if r.startswith("C"))
    for c in caps:
        nets = [pin_net.get((c, "1")), pin_net.get((c, "2"))]
        if None in nets or sum(is_ground(n) for n in nets) != 1:
            continue
        pwr = nets[0] if is_ground(nets[1]) else nets[1]
        cands = pins_on.get(pwr, [])
        if not cands:
            continue
        inst = compiled.parts[c].instance
        same = [x for x in cands if compiled.parts[x[0]].instance == inst]
        if not same:            # e.g. a regulator's output caps: they belong to the regulator, not a load
            continue
        ref, pin, name = min(same, key=lambda x: (used.get(x[:2], 0), x))
        used[(ref, pin)] = used.get((ref, pin), 0) + 1
        try:
            from hardforge.calc.units import parse_value
            val = parse_value(compiled.parts[c].value)
        except ValueError:
            val = 1e-6
        dmax = 2.0 if val <= 1.1e-6 else 5.0
        out.append({"type": "near", "part": c, "target": {"ref": ref, "pin": pin}, "dmax": dmax, "weight": 0.5,
                    "why": f"{c} {compiled.parts[c].value} between {pwr} and GND; {ref}.{name} power_in"})
    return out


def derive_diff_pairs(nets: dict) -> list[tuple[str, str]]:
    names = list(nets)
    out = []
    for pp, nn in _DIFF:
        for a in names:
            m = pp.match(a)
            if not m:
                continue
            for b in names:
                mb = nn.match(b)
                if mb and mb.group(1) == m.group(1) and a != b:
                    out.append((a, b))
    return sorted(set(out))


# ---------------------------------------------------------------- validate
def validate(spec: dict, compiled, strict_sources=("block:", "derived")) -> list[Finding]:
    """Cross-check every rule against the netlist, the library and the board. Rules from
    trusted sources that fail are errors (our bug); llm/user rules that fail are dropped.
    Every finding about a proposed rule carries a `fix` the AI architect can apply."""
    lib = default_library()
    pin_net = {(pr.ref, pr.pin): n for n, net in compiled.board.nets.items() for pr in net.nodes}
    edge_ok = {h.data.get("part") for h in compiled.hints if h.rule == "edge"}
    nets = set(compiled.board.nets)
    board = spec.get("board", {}) or {}
    W, H = board.get("w"), board.get("h")
    names = list(compiled.parts) + list(roles(compiled))
    out: list[Finding] = []
    seen_target: dict[str, str] = {}

    def bad(rule, code, msg, fix=None):
        trusted = str(rule.get("source", "")).startswith(strict_sources)
        out.append(Finding("error" if trusted else "warning", code, rule.get("id", ""), msg, fix))
        rule["_invalid"] = True

    def num(v, lo, hi):
        return isinstance(v, (int, float)) and lo <= v <= hi

    for r in spec.get("rules", []):
        t = r.get("type")
        src = str(r.get("source", ""))
        if t not in RULE_TYPES:
            bad(r, "RULE_TYPE", f"unknown rule type '{t}'", _sugg(t, sorted(RULE_TYPES)))
            continue
        if not src.startswith(TRUSTED_COORDS + strict_sources) and (
                t == "fixed" or any(k in r for k in COORD_KEYS)):
            bad(r, "LLM_COORDS", f"{t} rule carries coordinates/angles {[k for k in COORD_KEYS if k in r]}",
                "state intent only (edge side, region, apart, relative); the engine computes positions and "
                "rotations — fixed positions come from the user or a mechanical drawing")
            continue
        refs = ([r["part"]] if r.get("part") else []) + list(r.get("parts", []))
        if r.get("target"):
            refs.append(r["target"].get("ref"))
        missing = [x for x in refs if x not in compiled.parts]
        if missing:
            bad(r, "REF_UNKNOWN", f"no such part: {', '.join(map(str, missing))}",
                "; ".join(f"{m}: {_sugg(m, names) or 'use a designator or a block role like buck.CHF'}"
                          for m in missing))
            continue
        if t == "near":
            tg = r.get("target")
            if not tg:
                bad(r, "TARGET_MISSING", f"{r.get('part')}: target not resolvable ({r.get('why', '')})")
                continue
            dmax = r.get("dmax")
            if not num(dmax, 0.1, 60):
                bad(r, "DMAX_RANGE", f"dmax {dmax!r} outside 0.1–60 mm", "dmax in mm, typically 1–10")
                continue
            if tg.get("pin") is not None:
                part = lib.part(compiled.parts[tg["ref"]].part)
                pd = part.pin(str(tg["pin"]))
                if pd is None:
                    bad(r, "PIN_UNKNOWN", f"{tg['ref']} has no pin '{tg['pin']}'",
                        _sugg(tg["pin"], [p.name for p in part.pins] + [p.number for p in part.pins])
                        or f"pins: {', '.join(p.name for p in part.pins[:16])}")
                    continue
                tnet = pin_net.get((tg["ref"], pd.number))
                mine = {pin_net.get((r["part"], p.number)) for p in lib.part(compiled.parts[r["part"]].part).pins}
                if tnet is None or tnet not in mine:
                    on = sorted(f"{x}.{y}" for (x, y), n in pin_net.items()
                                if n in mine and x == tg["ref"]) if mine else []
                    bad(r, "NOT_CONNECTED", f"{r['part']} shares no net with {tg['ref']}.{pd.name} ({tnet})",
                        f"{r['part']} connects to {tg['ref']} pins {', '.join(on)}" if on else
                        f"{r['part']} is not connected to {tg['ref']}; pick a part on net {tnet}")
                    continue
                if r["part"].startswith("C") and _pin_type(pd.type) == "power_in":
                    other = mine - {tnet}
                    if not any(is_ground(n) for n in other if n):
                        out.append(Finding("warning", "DECAP_NO_GROUND", r.get("id", ""),
                                           f"{r['part']} on {tg['ref']}.{pd.name} has no ground pin"))
                key = r["part"]
                if key in seen_target and seen_target[key] != f"{tg['ref']}.{pd.number}" and r["part"].startswith("C"):
                    # a capacitor decouples one pin; the earlier (more trusted) rule wins
                    bad(r, "DECAP_TWO_PINS", f"{r['part']} already assigned to {seen_target[key]}, "
                                             f"not {tg['ref']}.{pd.number}",
                        f"drop this rule, or pick another capacitor on net {tnet}")
                    continue
                seen_target[key] = f"{tg['ref']}.{pd.number}"
        elif t == "edge":
            if r["part"] not in edge_ok and not src.startswith("user"):
                ref = r["part"]
                if not ref.startswith(("J", "P", "U", "ANT", "AE")):
                    bad(r, "EDGE_NOT_CONNECTOR", f"{ref} is not a connector/module",
                        "edge rules are for connectors, modules with antennas and user-facing parts; "
                        "use region for others")
                    continue
            if r.get("side") not in (None, *EDGES):
                bad(r, "EDGE_SIDE", f"side '{r.get('side')}' not in {EDGES}", _sugg(r.get("side"), EDGES))
        elif t == "diff_pair":
            if len(r.get("nets", [])) != 2 or any(n not in nets for n in r["nets"]):
                bad(r, "NET_UNKNOWN", f"diff pair nets {r.get('nets')} not in the netlist",
                    "; ".join(f"{n}: {_sugg(n, nets)}" for n in r.get("nets", []) if n not in nets))
        elif t == "noisy" and r.get("net") and not any(r["net"] == n or n.endswith("/" + r["net"]) for n in nets):
            bad(r, "NET_UNKNOWN", f"noisy net '{r['net']}' not in the netlist", _sugg(r["net"], nets))
        elif t == "thermal" and not num(r.get("dmin", THERMAL_MM), 0.5, 100):
            bad(r, "DMIN_RANGE", f"dmin {r.get('dmin')!r} outside 0.5–100 mm", "dmin in mm, e.g. 10")
        elif t == "apart":
            if len(r.get("parts", [])) != 2 or r["parts"][0] == r["parts"][1]:
                bad(r, "PARTS_COUNT", "apart needs two different parts", '"parts": ["buck.U", "mcu.U"]')
            elif not num(r.get("dmin"), 0.5, 100):
                bad(r, "DMIN_RANGE", f"dmin {r.get('dmin')!r} outside 0.5–100 mm", "dmin in mm, e.g. 10")
        elif t == "relative":
            tg = r.get("target") or {}
            if not r.get("part") or not tg.get("ref") or r["part"] == tg["ref"]:
                bad(r, "PARTS_COUNT", "relative needs part and target.ref (different parts)")
            elif not (num(r.get("dx", 0), -200, 200) and num(r.get("dy", 0), -200, 200)) or \
                    (W and H and (abs(r.get("dx", 0)) > W or abs(r.get("dy", 0)) > H)):
                bad(r, "OFFSET_RANGE", f"offset ({r.get('dx')}, {r.get('dy')}) larger than the board",
                    "dx/dy are centre-to-centre mm, within the board size")
            elif not num(r.get("tol", 2.0), 0.5, 50):
                bad(r, "TOL_RANGE", f"tol {r.get('tol')!r} outside 0.5–50 mm")
        elif t == "height":                       # low zone: parts taller than max_mm stay out of it
            rc = region_rect(r, board)
            if rc is None:
                bad(r, "REGION_RECT", "height needs rect [x0,y0,x1,y1] mm or frac [0..1] with a board size",
                    '"frac": [0, 0, 1, 0.5] is the top half')
            elif not num(r.get("max_mm"), 0.1, 50):
                bad(r, "HEIGHT_RANGE", f"max_mm {r.get('max_mm')!r} outside 0.1–50 mm", "max_mm in mm, e.g. 3")
            else:
                from hardforge.place.height import tall_parts
                r["parts"], unknown = tall_parts(compiled, float(r["max_mm"]))
                if unknown:
                    out.append(Finding("warning", "HEIGHT_UNKNOWN", r.get("id", ""),
                                       f"height unknown, kept out of the zone: {', '.join(sorted(unknown))}",
                                       "give these parts height_mm in the library if they are low enough"))
        elif t == "region":
            rc = region_rect(r, board)
            if rc is None:
                bad(r, "REGION_RECT", "region needs rect [x0,y0,x1,y1] mm or frac [0..1] with a board size",
                    '"frac": [0, 0, 0.5, 1] is the left half')
            elif not (0 <= rc[0] < rc[2] and 0 <= rc[1] < rc[3]) or (W and H and (rc[2] > W + 1e-6 or rc[3] > H + 1e-6)):
                bad(r, "REGION_RECT", f"region {[round(v, 1) for v in rc]} is reversed or outside the board",
                    "x0 < x1, y0 < y1, inside the board")
            elif not r.get("parts"):
                bad(r, "PARTS_COUNT", "region needs parts")
    _check_geometry(spec, compiled, out, bad)
    # coverage: decoupling caps without any rule (an LLM that forgot one)
    have = {r["part"] for r in spec.get("rules", []) if r.get("type") == "near" and not r.get("_invalid")}
    for c in derive_decoupling(compiled, pin_net):
        if c["part"] not in have:
            out.append(Finding("warning", "DECAP_UNCOVERED", "", f"{c['part']}: {c['why']} — no placement rule"))
    return out


GAP = 0.25


def _check_geometry(spec, compiled, out, bad) -> None:
    """Feasibility before placement: area, edge length, region capacity, and apart rules
    that near/relative chains make impossible."""
    board = spec.get("board", {}) or {}
    W, H = board.get("w"), board.get("h")
    rules = [r for r in spec.get("rules", []) if not r.get("_invalid")]
    sz = _sizes(compiled)
    if W and H:
        area = sum((w + GAP) * (h + GAP) for w, h, _ in sz.values())
        use = area / (W * H)
        if use > 0.9:
            out.append(Finding("error", "BOARD_AREA", "", f"courtyards need {area:.0f} mm² = {100 * use:.0f}% of "
                               f"{W:g}×{H:g} mm; placement cannot fit",
                               f"board ≥ {math.sqrt(area / 0.8):.0f}×{math.sqrt(area / 0.8):.0f} mm equivalent, "
                               "two-sided assembly, or smaller packages"))
        elif use > 0.82:
            out.append(Finding("warning", "BOARD_DENSE", "", f"courtyards fill {100 * use:.0f}% of the board; "
                               "placement may fail or routing get tight"))
        # edges: parts assigned to one side must fit along it
        last: dict[str, dict] = {}          # a later rule (a proposal) overrides a part's side
        for r in rules:
            if r["type"] == "edge" and r.get("side") and r.get("part") in sz:
                last[r["part"]] = r
        along: dict[str, list] = {}
        for ref, r in last.items():
            along.setdefault(r["side"], []).append((r, edge_extent(sz[ref][2])))
        for side, items in along.items():
            length = (W if side in ("top", "bottom") else H) - 1.0
            need = sum(v + GAP for _, v in items)
            if need > length:
                worst = max(items, key=lambda x: str(x[0].get("source", "")).startswith(("llm", "user")))[0]
                bad(worst, "EDGE_FULL", f"{side} edge: {', '.join(x[0]['part'] for x in items)} need "
                    f"{need:.1f} mm of {length:.1f} mm", "move one connector to another edge")
    for r in rules:
        if r["type"] == "region" and not r.get("_invalid"):
            rc = region_rect(r, board)
            if rc is None:
                continue
            need = sum((sz[p][0] + GAP) * (sz[p][1] + GAP) for p in r["parts"] if p in sz) * 1.3
            have = (rc[2] - rc[0]) * (rc[3] - rc[1])
            if need > have:
                msg = f"region {[round(v, 1) for v in rc]} holds {have:.0f} mm², its parts need ~{need:.0f} mm²"
                if r.get("hard"):
                    bad(r, "REGION_TOO_SMALL", msg, "enlarge the region or make it soft (hard: false)")
                else:
                    out.append(Finding("warning", "REGION_TIGHT", r.get("id", ""), msg, "enlarge the region"))
    # apart vs chains of near/relative: an upper bound on centre distance
    def half_diag(p):
        return math.hypot(sz[p][0], sz[p][1]) / 2 if p in sz else 0.0
    adj: dict[str, list] = {}
    for r in rules:
        if r.get("_invalid"):
            continue
        if r["type"] == "near" and r.get("target"):
            a, b, ub = r["part"], r["target"]["ref"], r["dmax"] + half_diag(r["part"]) + half_diag(r["target"]["ref"])
        elif r["type"] == "relative":
            a, b = r["part"], r["target"]["ref"]
            ub = math.hypot(r.get("dx", 0), r.get("dy", 0)) + r.get("tol", 2.0)
        else:
            continue
        adj.setdefault(a, []).append((b, ub))
        adj.setdefault(b, []).append((a, ub))
    for r in rules:
        if r["type"] == "apart" and not r.get("_invalid"):
            a, b = r["parts"]
            ub = _shortest(adj, a, b)
            if ub < r["dmin"]:
                bad(r, "CONFLICT", f"apart {a}–{b} needs ≥ {r['dmin']:g} mm but near/relative rules keep them "
                    f"within ~{ub:.1f} mm", "relax dmin, or the near/relative rules linking them")


def _shortest(adj, s, t) -> float:
    import heapq
    dist, pq = {s: 0.0}, [(0.0, s)]
    while pq:
        d, u = heapq.heappop(pq)
        if u == t:
            return d
        if d > dist.get(u, 1e18):
            continue
        for v, w in adj.get(u, []):
            if d + w < dist.get(v, 1e18):
                dist[v] = d + w
                heapq.heappush(pq, (d + w, v))
    return float("inf")


def merge_llm_rules(spec: dict, rules: list[dict], compiled, source: str = "llm") -> list[Finding]:
    """Add proposed rules (from the AI architect or the user), validate them, keep only
    the valid ones. Returns all findings."""
    base = len(spec["rules"])
    for i, r in enumerate(rules):
        r = resolve_roles(r, compiled)
        r["source"] = source
        r["id"] = f"{source}{i + 1}"
        spec["rules"].append(r)
    expand_thermal(spec["rules"], compiled)
    findings = validate(spec, compiled)
    spec["rules"] = spec["rules"][:base] + [r for r in spec["rules"][base:] if not r.get("_invalid")]
    return findings


def dump(spec: dict, path: Path) -> Path:
    clean = {**spec, "rules": [{k: v for k, v in r.items() if not k.startswith("_")} for r in spec["rules"]]}
    Path(path).write_text(json.dumps(clean, indent=2, ensure_ascii=False), encoding="utf-8")
    return Path(path)
