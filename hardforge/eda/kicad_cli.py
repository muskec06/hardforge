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


def _run(*args: str, timeout: float | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["kicad-cli", *args], capture_output=True, text=True, timeout=timeout)


def erc(sch: Path) -> list[dict]:
    """Return ERC violations (each: severity, type, description, items)."""
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "erc.json"
        _run("sch", "erc", "--format", "json", "--severity-all", "-o", str(out), str(sch))
        if not out.exists():
            raise RuntimeError(f"kicad-cli ERC did not run: {sch}")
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


def schematic_netlist(sch: Path, timeout: float | None = None) -> Board:
    from hardforge.eda.kicad_netlist import _parse_sexpr
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "rt.net"
        r = _run("sch", "export", "netlist", "--format", "kicadsexpr", "-o", str(out), str(sch), timeout=timeout)
        if not out.is_file():
            raise RuntimeError(f"kicad-cli could not read the schematic: {(r.stderr or r.stdout).strip()[:300]}")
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
                           "compiler net not found in the schematic: " + ", ".join(f"{r}.{p}" for r, p in sorted(grp))))
    for grp in sorted(b - a, key=sorted):
        out.append(Finding("error", "SCH_NET_MISMATCH",
                           "extra/different net in the schematic: " + ", ".join(f"{r}.{p}" for r, p in sorted(grp))))
    missing = set(expected.components) - set(got.components)
    if missing:
        out.append(Finding("error", "SCH_MISSING_PART", "part missing from the schematic: " + ", ".join(sorted(missing))))
    return out


def pin_nets(sch: Path) -> dict[tuple[str, str], str]:
    """(ref, pin) -> net name exactly as KiCad derives it from the schematic, including the
    per-pin "unconnected-(…)" nets. Boards must use these names, otherwise the schematic
    parity check reports net conflicts."""
    got = schematic_netlist(sch)
    return {(n.ref, n.pin): net.name for net in got.nets.values() for n in net.nodes
            if not n.ref.startswith("#")}


def pcb_drc(pcb: Path, parity: bool = True) -> dict:
    """Run KiCad DRC. Returns {violations, unconnected_items, schematic_parity} lists."""
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "drc.json"
        args = ["pcb", "drc", "--format", "json", "--severity-all", "-o", str(out)]
        if parity:
            args.append("--schematic-parity")
        _run(*args, str(pcb))
        if not out.exists():
            raise RuntimeError(f"kicad-cli DRC did not run: {pcb}")
        data = json.loads(out.read_text())
    return {k: data.get(k, []) for k in ("violations", "unconnected_items", "schematic_parity")}


def export_pcb_svg(pcb: Path, out: Path, layers: str = "F.Cu,F.SilkS,F.CrtYd,Edge.Cuts") -> Path:
    """Board view (front layers, board area only) as one SVG."""
    pcb, out = Path(pcb), Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    _run("pcb", "export", "svg", "--layers", layers, "--mode-single", "--page-size-mode", "1",
         "--exclude-drawing-sheet", "-o", str(out), str(pcb))
    if out.exists():
        import re
        svg = re.sub(r"<!DOCTYPE[^>]*>", "", out.read_text(encoding="utf-8"), count=1, flags=re.S)
        # page-size mode 1 keeps page coordinates (1 unit = 1 mm); crop to outline + courtyards
        from hardforge.eda.pcb_preview import board_bounds
        x0, y0, x1, y1 = board_bounds(pcb, margin=2.0)
        svg = re.sub(r'width="[^"]*mm" height="[^"]*mm" viewBox="[^"]*"',
                     f'width="{x1 - x0:.2f}mm" height="{y1 - y0:.2f}mm" '
                     f'viewBox="{x0:.3f} {y0:.3f} {x1 - x0:.3f} {y1 - y0:.3f}"', svg, count=1)
        out.write_text(svg, encoding="utf-8")
    return out
