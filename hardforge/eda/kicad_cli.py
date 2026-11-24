"""Thin wrappers around kicad-cli: ERC, schematic netlist round-trip, SVG export."""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from hardforge.core.model import Board
from hardforge.eda.checks import Finding


def available() -> bool:
    return shutil.which("kicad-cli") is not None


def _run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["kicad-cli", *args], capture_output=True, text=True)


def erc(sch: Path) -> list[dict]:
    """Return ERC violations (each: severity, type, description, items)."""
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "erc.json"
        _run("sch", "erc", "--format", "json", "--severity-all", "-o", str(out), str(sch))
        if not out.exists():
            raise RuntimeError(f"kicad-cli ERC çalışmadı: {sch}")
        data = json.loads(out.read_text())
    return [v for s in data.get("sheets", []) for v in s.get("violations", [])]


def export_svg(sch: Path, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    _run("sch", "export", "svg", "--no-background-color", "-o", str(out_dir), str(sch))
    svg = out_dir / (sch.stem + ".svg")
    if svg.exists():          # drop the DTD line: web viewers/sandboxes reject DOCTYPE in SVG
        import re
        svg.write_text(re.sub(r"<!DOCTYPE[^>]*>", "", svg.read_text(encoding="utf-8"), count=1, flags=re.S),
                       encoding="utf-8")
    return svg


def schematic_netlist(sch: Path) -> Board:
    from hardforge.eda.kicad_netlist import _parse_sexpr
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "rt.net"
        _run("sch", "export", "netlist", "--format", "kicadsexpr", "-o", str(out), str(sch))
        return _parse_sexpr(out.read_text())


def _partition(board: Board, skip_single: bool = True) -> set[frozenset]:
    parts = set()
    for net in board.nets.values():
        nodes = frozenset((n.ref, n.pin) for n in net.nodes if not n.ref.startswith("#"))
        if len(nodes) > (1 if skip_single else 0):
            parts.add(nodes)
    return parts


def roundtrip(expected: Board, sch: Path) -> list[Finding]:
    """Compare connectivity (which pins are tied together), independent of net names."""
    got = schematic_netlist(sch)
    a, b = _partition(expected), _partition(got)
    out: list[Finding] = []
    for grp in sorted(a - b, key=sorted):
        out.append(Finding("error", "SCH_NET_MISMATCH",
                           "derleyici netini şemada bulamadım: " + ", ".join(f"{r}.{p}" for r, p in sorted(grp))))
    for grp in sorted(b - a, key=sorted):
        out.append(Finding("error", "SCH_NET_MISMATCH",
                           "şemada fazladan/farklı net: " + ", ".join(f"{r}.{p}" for r, p in sorted(grp))))
    missing = set(expected.components) - set(got.components)
    if missing:
        out.append(Finding("error", "SCH_MISSING_PART", "şemada eksik parça: " + ", ".join(sorted(missing))))
    return out
