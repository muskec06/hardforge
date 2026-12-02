"""Automatic validation of a drafted block (Faz C: datasheet → AI block draft → checks → human approval).

A draft is a block YAML plus, optionally, new catalog entries (parts YAML). The checks are the same gates the
curated library passes:

  1. parts      every new catalog entry matches the official KiCad symbol (pin numbers, names, types) and
                its footprint exists
  2. schema     the block parses (ports, params, parts, nets, calc, placement)
  3. compile    the block compiles in a harness design (every port on its own net, default params): parts,
                pin names, `when`, calcs, currents
  4. decoupling every power_in port's net has a capacitor inside the block (warning)
  5. placement  the block's placement rules are valid on the harness (pins exist, parts share nets)
  6. erc        KiCad ERC on the harness schematic has no errors (when kicad-cli is installed)

`check_block` never raises on bad input: every problem is a failed check with a message the drafting model
(or a reviewer) can act on.
"""
from __future__ import annotations

import copy
import re
import tempfile
from pathlib import Path
from typing import Optional

from hardforge.core import yamlio

from hardforge.circuit.library import BlockDef, Library, PartDef, default_library


def _check(name: str, ok: bool, detail: str = "", severity: str = "error") -> dict:
    return {"check": name, "ok": ok, "severity": "ok" if ok else severity, "detail": detail}


def harness(block: BlockDef) -> dict:
    """A one-block design: each port on a net of its own name (grounds on GND)."""
    ports = {p: ("GND" if d.type == "ground" else p) for p, d in block.ports.items()}
    return {"name": f"check_{block.name}", "blocks": {"dut": {"block": block.name, "ports": ports}}}


def check_block(block_yaml: str, parts_yaml: Optional[str] = None, erc: bool = True,
                base: Optional[Library] = None) -> dict:
    from hardforge.circuit.library import using_library
    lib = copy.copy(base or default_library())
    lib.parts, lib.blocks = dict(lib.parts), dict(lib.blocks)
    with using_library(lib):              # every stage that looks parts up sees the draft's new entries
        return _check_block(block_yaml, parts_yaml, erc, lib)


def _check_block(block_yaml, parts_yaml, erc, lib) -> dict:
    from hardforge.eda.kicad_lib import validate_part
    checks: list[dict] = []

    # 1) parts
    new_parts: list[str] = []
    if parts_yaml and parts_yaml.strip():
        try:
            raw = yamlio.loads(parts_yaml) or {}
            if not isinstance(raw, dict):
                raise ValueError("parts YAML must map part keys to entries")
            for k, v in raw.items():
                pd = PartDef(key=str(k), **v)
                errs = [f.message for f in validate_part(pd) if f.severity == "error"]
                checks.append(_check(f"part {k}", not errs, "; ".join(errs[:6]) or f"{pd.symbol} · {len(pd.pins)} pin"))
                lib.parts[pd.key] = pd
                new_parts.append(pd.key)
        except Exception as e:
            checks.append(_check("parts", False, f"{type(e).__name__}: {e}"))

    # 2) schema
    try:
        blk = BlockDef(**(yamlio.loads(block_yaml) or {}))
    except Exception as e:
        checks.append(_check("schema", False, f"{type(e).__name__}: {e}"))
        return _report(checks, None, new_parts)
    checks.append(_check("schema", True, f"{len(blk.parts)} parts, {len(blk.ports)} ports, {len(blk.params)} parameters"))
    lib.blocks[blk.name] = blk

    # 3) compile
    from hardforge.circuit.compiler import Compiler, Design
    try:
        cd = Compiler(lib).compile(Design(**harness(blk)))
    except Exception as e:
        checks.append(_check("compile", False, f"{type(e).__name__}: {e}"))
        return _report(checks, blk, new_parts)
    errs = [f"{i.path}: {i.message}" for i in cd.issues if i.severity == "error"]
    warns = [f"{i.path}: {i.message}" for i in cd.issues if i.severity == "warning"
             and "not connected" not in i.message]
    checks.append(_check("compile", not errs, "; ".join(errs[:6]) or f"{len(cd.parts)} parts, {len(cd.board.nets)} nets"))
    if warns:
        checks.append(_check("calc/warnings", False, "; ".join(warns[:6]), severity="warning"))
    if errs:
        return _report(checks, blk, new_parts)

    # 4) decoupling: an IC supply pin on a power_in port's net needs a capacitor in the block
    from hardforge.core.model import PinType
    for port, d in blk.ports.items():
        if d.type != "power_in":
            continue
        net = cd.board.nets.get(port)
        if net is None or not any(p.type == PinType.POWER_IN and not p.ref.startswith(("C", "R", "D", "J"))
                                  for p in net.nodes):
            continue                                  # pass-through supply (switch, load, pull-up only)
        has = any(p.ref.startswith("C") for p in net.nodes)
        # an optional supply whose capacitor comes with the option that uses it (nRF52840 VBUS with usb: true)
        opt_cap = not has and getattr(d, "optional", False) and any(
            str(ep).split(".", 1)[0] in blk.parts and blk.parts[str(ep).split(".", 1)[0]].when is not None
            and blk.parts[str(ep).split(".", 1)[0]].part.startswith("C") for ep in blk.nets.get(port, []))
        checks.append(_check(f"decoupling {port}", has or opt_cap, "capacitor present" if has else
                             "capacitor added with the option that uses this supply" if opt_cap else
                             "no capacitor inside the block on this power input", severity="warning"))

    # 5) placement rules
    try:
        from hardforge.place import spec as pspec
        # role targets ('connector', 'peer') name parts of other blocks: unresolvable in a one-block harness
        bad = [f.message for f in pspec.validate(pspec.build_spec(cd), cd)
               if f.severity == "error" and "target not resolvable" not in f.message]
        checks.append(_check("placement", not bad, "; ".join(bad[:4]) or f"{len(blk.placement)} rules"))
    except Exception as e:
        checks.append(_check("placement", False, f"{type(e).__name__}: {e}"))

    # 6) ERC on the harness schematic
    if erc:
        checks.append(_erc(cd, set(blk.ports)))
    return _report(checks, blk, new_parts)


def _erc(cd, ports: set = frozenset()) -> dict:
    from hardforge.eda import kicad_cli
    if not kicad_cli.available():
        return _check("erc", True, "no kicad-cli: skipped", severity="ok")
    import json
    import subprocess
    from hardforge.eda.kicad_sch import write_schematic
    with tempfile.TemporaryDirectory() as td:
        sch = Path(td) / "check.kicad_sch"
        write_schematic(cd, sch)
        out = Path(td) / "erc.json"
        subprocess.run(["kicad-cli", "sch", "erc", "--format", "json", "--severity-all", "-o", str(out), str(sch)],
                       capture_output=True, text=True, timeout=120)
        if not out.exists():
            return _check("erc", False, "ERC did not run")
        viol = [v for s in json.loads(out.read_text()).get("sheets", []) for v in s.get("violations", [])]
    pin_net = {(p.ref, p.pin): n for n, net in cd.board.nets.items() for p in net.nodes}

    def external(v) -> bool:
        """'not driven' on a port's net: in a real design another block drives it."""
        if "not driven" not in (v.get("description") or ""):
            return False
        for it in v.get("items", []):
            m = re.match(r"Symbol (\S+) Pin (\S+)", it.get("description", ""))
            if m and pin_net.get((m.group(1), m.group(2))) in ports:
                return True
        return False
    errs = [v for v in viol if v.get("severity") == "error" and not external(v)]
    detail = "; ".join(f"{v.get('description')} ({', '.join(i.get('description', '') for i in v.get('items', [])[:2])})"
                       for v in errs[:4])
    return _check("erc", not errs, detail or f"0 errors, {len(viol)} warnings")


def _report(checks: list[dict], blk: Optional[BlockDef], new_parts: list[str]) -> dict:
    errors = [c for c in checks if not c["ok"] and c["severity"] == "error"]
    return {"ok": not errors, "block": blk.name if blk else None, "new_parts": new_parts,
            "errors": len(errors), "warnings": sum(not c["ok"] and c["severity"] == "warning" for c in checks),
            "checks": checks}
