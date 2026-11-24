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

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Optional

from hardforge.circuit.library import default_library
from hardforge.core.model import PinType

SPEC_VERSION = 1
RULE_TYPES = {"near", "hot_loop", "noisy", "edge", "ui", "diff_pair", "keepout", "fixed"}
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
            elif to == "connector":
                mine = nets_of.get(d.get("part"), set())
                cands = [r for r in edge_parts if r != d.get("part") and nets_of.get(r, set()) & mine]
                target = {"ref": cands[0]} if cands else None
            if target is None:
                add({"type": "near", "part": d.get("part"), "target": None, "source": src,
                     "why": f"unresolved target '{to}'"})
                continue
            add({"type": "near", "part": d.get("part"), "target": target,
                 "dmax": float(d.get("max_mm", 10.0 if h.rule == "edge_near" else 5.0)), "weight": 1.0,
                 "source": src, "why": f"{h.rule} {d.get('part')}→{to}"})
        elif h.rule in ("hot_loop", "ui"):
            add({"type": h.rule, "parts": list(d.get("parts", [])), "source": src})
        elif h.rule == "noisy":
            add({"type": "noisy", "parts": list(d.get("parts", [])), "net": d.get("net", ""),
                 "antenna_mm": 10.0, "module_mm": 5.0, "source": src})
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
    """Cross-check every rule against the netlist and the library. Rules from trusted
    sources that fail are errors (our bug); llm/user rules that fail are dropped."""
    lib = default_library()
    pin_net = {(pr.ref, pr.pin): n for n, net in compiled.board.nets.items() for pr in net.nodes}
    edge_ok = {h.data.get("part") for h in compiled.hints if h.rule == "edge"}
    nets = set(compiled.board.nets)
    out: list[Finding] = []
    seen_target: dict[str, str] = {}

    def bad(rule, code, msg):
        trusted = str(rule.get("source", "")).startswith(strict_sources)
        out.append(Finding("error" if trusted else "warning", code, rule.get("id", ""), msg))
        rule["_invalid"] = True

    for r in spec.get("rules", []):
        t = r.get("type")
        if t not in RULE_TYPES:
            bad(r, "RULE_TYPE", f"unknown rule type '{t}'")
            continue
        refs = ([r["part"]] if r.get("part") else []) + list(r.get("parts", []))
        if r.get("target"):
            refs.append(r["target"].get("ref"))
        missing = [x for x in refs if x not in compiled.parts]
        if missing:
            bad(r, "REF_UNKNOWN", f"no such part: {', '.join(map(str, missing))}")
            continue
        if t == "near":
            tg = r.get("target")
            if not tg:
                bad(r, "TARGET_MISSING", f"{r.get('part')}: target not resolvable ({r.get('why', '')})")
                continue
            dmax = r.get("dmax")
            if not isinstance(dmax, (int, float)) or not 0.1 <= dmax <= 60:
                bad(r, "DMAX_RANGE", f"dmax {dmax!r} outside 0.1–60 mm")
                continue
            if tg.get("pin") is not None:
                pd = lib.part(compiled.parts[tg["ref"]].part).pin(str(tg["pin"]))
                if pd is None:
                    bad(r, "PIN_UNKNOWN", f"{tg['ref']} has no pin '{tg['pin']}'")
                    continue
                tnet = pin_net.get((tg["ref"], pd.number))
                mine = {pin_net.get((r["part"], p.number)) for p in lib.part(compiled.parts[r["part"]].part).pins}
                if tnet is None or tnet not in mine:
                    bad(r, "NOT_CONNECTED", f"{r['part']} shares no net with {tg['ref']}.{pd.name} ({tnet})")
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
                                             f"not {tg['ref']}.{pd.number}")
                    continue
                seen_target[key] = f"{tg['ref']}.{pd.number}"
        elif t == "edge":
            if r["part"] not in edge_ok and not str(r.get("source", "")).startswith("user"):
                ref = r["part"]
                if not ref.startswith(("J", "P", "U", "ANT", "AE")):
                    bad(r, "EDGE_NOT_CONNECTOR", f"{ref} is not a connector/module")
                    continue
            if r.get("side") not in (None, *EDGES):
                bad(r, "EDGE_SIDE", f"side '{r.get('side')}' not in {EDGES}")
        elif t == "diff_pair":
            if len(r.get("nets", [])) != 2 or any(n not in nets for n in r["nets"]):
                bad(r, "NET_UNKNOWN", f"diff pair nets {r.get('nets')} not in the netlist")
        elif t == "noisy" and r.get("net") and not any(r["net"] == n or n.endswith("/" + r["net"]) for n in nets):
            bad(r, "NET_UNKNOWN", f"noisy net '{r['net']}' not in the netlist")
    # coverage: decoupling caps without any rule (an LLM that forgot one)
    have = {r["part"] for r in spec.get("rules", []) if r.get("type") == "near" and not r.get("_invalid")}
    for c in derive_decoupling(compiled, pin_net):
        if c["part"] not in have:
            out.append(Finding("warning", "DECAP_UNCOVERED", "", f"{c['part']}: {c['why']} — no placement rule"))
    return out


def merge_llm_rules(spec: dict, rules: list[dict], compiled, source: str = "llm") -> list[Finding]:
    """Add proposed rules (from the AI architect or the user), validate them, keep only
    the valid ones. Returns all findings."""
    base = len(spec["rules"])
    for i, r in enumerate(rules):
        r = dict(r)
        r["source"] = source
        r["id"] = f"{source}{i + 1}"
        spec["rules"].append(r)
    findings = validate(spec, compiled)
    spec["rules"] = spec["rules"][:base] + [r for r in spec["rules"][base:] if not r.get("_invalid")]
    return findings


def dump(spec: dict, path: Path) -> Path:
    clean = {**spec, "rules": [{k: v for k, v in r.items() if not k.startswith("_")} for r in spec["rules"]]}
    Path(path).write_text(json.dumps(clean, indent=2, ensure_ascii=False), encoding="utf-8")
    return Path(path)
