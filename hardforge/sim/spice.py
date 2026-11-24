"""Schematic -> SPICE netlist -> ngspice (batch) -> measurements -> checks.
Passive parts and discrete semis are translated automatically; ICs use
subcircuit models from the model library, or are reported as unmodelled."""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from hardforge.core.model import Board

_SI = {"T": 1e12, "G": 1e9, "MEG": 1e6, "M": 1e-3, "K": 1e3, "R": 1, "U": 1e-6, "µ": 1e-6,
       "N": 1e-9, "P": 1e-12, "F": 1e-15}

DEFAULT_MODELS = {
    "D_1N4148": ".model D_1N4148 D(Is=2.52n Rs=0.568 N=1.752 Cjo=4p M=0.4 tt=20n Bv=100 Ibv=100u)",
    "D_1N4007": ".model D_1N4007 D(Is=7.02n Rs=0.034 N=1.8 Cjo=10p Bv=1000)",
    "D_LED": ".model D_LED D(Is=1e-20 N=1.8 Rs=5)",
    "Q_NPN": ".model Q_NPN NPN(Is=6.7f Bf=200 Vaf=74 Rb=10 Rc=1 Cjc=3.6p Cje=4.5p Tf=0.3n)",
    "M_NMOS": ".model M_NMOS NMOS(Vto=1.6 Kp=0.5 Lambda=0.01)",
}


def parse_value(text: str) -> Optional[float]:
    """'4.7k' -> 4700, '4k7' -> 4700, '100nF' -> 1e-7, '10u' -> 1e-5."""
    t = text.strip().upper().replace("Ω", "").replace("OHM", "")
    t = re.sub(r"(F|H|V|A)$", "", t)
    m = re.fullmatch(r"(\d+)([KMRUNP]|MEG)(\d+)", t)          # 4K7 notation
    if m:
        return float(f"{m.group(1)}.{m.group(3)}") * _SI[m.group(2)]
    m = re.fullmatch(r"(\d+(?:\.\d+)?(?:E[-+]?\d+)?)(MEG|[TGMKRUNPFµ])?", t)
    if not m:
        return None
    return float(m.group(1)) * (_SI[m.group(2)] if m.group(2) else 1.0)


@dataclass
class Source:
    net: str
    dc: float = 0.0
    kind: str = "dc"           # dc | step | pwl
    pwl: list[tuple[float, float]] = field(default_factory=list)
    series_r: float = 0.05


@dataclass
class SpiceCheck:
    name: str
    expr: str                  # ngspice vector, e.g. "v(+3V3)" or "i(Vsrc_5V)"
    op: str                    # max | min | final
    lt: Optional[float] = None
    gt: Optional[float] = None


@dataclass
class SpiceDeck:
    text: str
    unmodelled: list[str]
    node_names: dict[str, str]


def _node(net_name: str, gnd_names: set[str]) -> str:
    if net_name in gnd_names:
        return "0"
    return re.sub(r"[^0-9A-Za-z_]", "_", net_name.rsplit("/", 1)[-1]).strip("_") or "n"


def build_deck(board: Board, sources: list[Source], tstop: float = 10e-3, tstep: float = 1e-6,
               vectors: list[str] | None = None, extra: list[str] | None = None,
               subckts: dict[str, str] | None = None) -> SpiceDeck:
    gnd = {n.name for n in board.nets.values() if n.is_ground}
    pins: dict[str, dict[str, str]] = {}
    for net in board.nets.values():
        for node in net.nodes:
            pins.setdefault(node.ref, {})[node.pin] = _node(net.name, gnd)
            if node.function:
                pins[node.ref][node.function.upper()] = _node(net.name, gnd)
    names = {net.name: _node(net.name, gnd) for net in board.nets.values()}
    L = [f"* HardForge auto-generated deck for {board.name}", ".option noacct"]
    used_models: set[str] = set()
    unmodelled: list[str] = []
    subckts = subckts or {}

    for ref, comp in sorted(board.components.items()):
        p = pins.get(ref, {})
        nums = [p[k] for k in sorted((k for k in p if k.isdigit()), key=int)]
        pre = comp.prefix
        if pre in ("R", "C", "L") and len(nums) == 2:
            v = parse_value(comp.value)
            if v is None:
                unmodelled.append(f"{ref}: cannot parse value '{comp.value}'")
                continue
            L.append(f"{pre}{ref} {nums[0]} {nums[1]} {v:g}")
        elif pre == "D" and len(nums) == 2:
            a = p.get("A", nums[0]); k = p.get("K", nums[1])
            ident = comp.ident()
            model = "D_LED" if "LED" in ident else ("D_1N4007" if "4007" in ident or "400" in ident else "D_1N4148")
            used_models.add(model)
            L.append(f"D{ref} {a} {k} {model}")
        elif pre == "Q" and len(p) >= 3:
            if {"B", "C", "E"} <= p.keys():
                used_models.add("Q_NPN")
                L.append(f"Q{ref} {p['C']} {p['B']} {p['E']} Q_NPN")
            elif {"G", "D", "S"} <= p.keys():
                used_models.add("M_NMOS")
                L.append(f"M{ref} {p['D']} {p['G']} {p['S']} {p['S']} M_NMOS")
            else:
                unmodelled.append(f"{ref}: transistor pins not named B/C/E or G/D/S")
        elif pre == "K":
            # relay coil approximated as R+L between the two coil pins
            coil = [p[k] for k in ("A1", "A2") if k in p] or nums[:2]
            if len(coil) == 2:
                mid = f"{ref}_mid"
                L.append(f"RK{ref} {coil[0]} {mid} 70")
                L.append(f"LK{ref} {mid} {coil[1]} 50m")
        elif comp.value.upper() in subckts or comp.mpn.upper() in subckts:
            key = comp.mpn.upper() if comp.mpn.upper() in subckts else comp.value.upper()
            body = subckts[key]
            order = re.match(r"\.subckt\s+\S+\s+(.*)", body.splitlines()[0], re.I).group(1).split()
            L.append(f"X{ref} " + " ".join(p.get(n.upper(), f"{ref}_{n}") for n in order) + f" {key}")
            L.append(body)
        else:
            unmodelled.append(f"{ref} ({comp.value})")

    for s in sources:
        n = names.get(s.net) or _node(s.net, gnd)
        vname = f"Vsrc_{n}"
        if s.kind == "pwl" and s.pwl:
            wave = "PWL(" + " ".join(f"{t:g} {v:g}" for t, v in s.pwl) + ")"
        elif s.kind == "step":
            wave = f"PWL(0 0 10u {s.dc:g})"
        else:
            wave = f"DC {s.dc:g}"
        L.append(f"{vname} {n}_src 0 {wave}")
        L.append(f"Rsrc_{n} {n}_src {n} {s.series_r:g}")

    L += [DEFAULT_MODELS[m] for m in sorted(used_models)]
    L += extra or []
    L.append(f".tran {tstep:g} {tstop:g} uic")
    vecs = vectors or [f"v({names[k]})" for k in names if names[k] != "0"][:12]
    L += [".control", "set filetype=ascii", "run", f"wrdata __OUT__ time {' '.join(vecs)}", ".endc", ".end"]
    return SpiceDeck("\n".join(L) + "\n", unmodelled, names)


@dataclass
class SpiceResult:
    ok: bool
    available: bool
    log: str = ""
    columns: dict[str, list[float]] = field(default_factory=dict)
    checks: list[dict] = field(default_factory=list)


def run_ngspice(deck: SpiceDeck, vectors: list[str], checks: list[SpiceCheck] = (), timeout: int = 120) -> SpiceResult:
    exe = shutil.which("ngspice")
    if not exe:
        return SpiceResult(False, False, "ngspice not installed")
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "out.data"
        cir = Path(td) / "deck.cir"
        cir.write_text(deck.text.replace("__OUT__", str(out)))
        p = subprocess.run([exe, "-b", str(cir)], capture_output=True, text=True, timeout=timeout)
        if not out.exists():
            return SpiceResult(False, True, p.stdout + p.stderr)
        rows = [list(map(float, ln.split())) for ln in out.read_text().splitlines() if ln.strip()]
    cols: dict[str, list[float]] = {"time": [r[0] for r in rows]}
    # wrdata writes (time, value) pairs per vector
    for i, v in enumerate(vectors):
        cols[v] = [r[2 * i + 1] for r in rows]
    res = SpiceResult(True, True, p.stdout[-4000:], cols)
    for c in checks:
        data = cols.get(c.expr, [])
        if not data:
            res.checks.append({"name": c.name, "pass": False, "why": f"vector {c.expr} missing"})
            res.ok = False
            continue
        val = {"max": max, "min": min, "final": lambda d: d[-1]}[c.op](data)
        good = (c.lt is None or val < c.lt) and (c.gt is None or val > c.gt)
        res.checks.append({"name": c.name, "pass": good, "value": val, "lt": c.lt, "gt": c.gt})
        res.ok &= good
    return res
