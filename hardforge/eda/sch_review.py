"""Review an existing KiCad design: export its netlist with kicad-cli and run the design checks on it.

Works on any schematic, not only ones HardForge generated: the checks read the netlist (parts, pins, nets),
so a hand-drawn KiCad project gets the same pin-mux, TVS, CAN, charger and power checks."""
from __future__ import annotations

from pathlib import Path

from hardforge.core.model import Board
from hardforge.eda.kicad_netlist import load_netlist

NETLIST_SUFFIXES = (".net", ".xml")


def _schematic(path: Path) -> Path:
    if path.is_dir():
        pros = sorted(path.glob("*.kicad_pro"))
        if len(pros) != 1:
            raise ValueError(f"{path}: expected one .kicad_pro in the folder, found {len(pros)}")
        path = pros[0]
    if path.suffix == ".kicad_pro":
        path = path.with_suffix(".kicad_sch")
    if path.suffix != ".kicad_sch" or not path.is_file():
        raise ValueError(f"{path}: not a KiCad schematic (.kicad_sch / .kicad_pro / project folder)")
    return path


def load_design(path: Path | str, timeout: float | None = None) -> Board:
    """Board from a netlist file, a .kicad_sch, a .kicad_pro or a folder holding one KiCad project."""
    path = Path(path)
    if path.suffix in NETLIST_SUFFIXES and path.is_file():
        return load_netlist(path)
    from hardforge.eda import kicad_cli
    sch = _schematic(path)
    if not kicad_cli.available():
        raise RuntimeError("kicad-cli not found: install KiCad 8+ or export the netlist yourself (.net)")
    try:
        return kicad_cli.schematic_netlist(sch, timeout)
    except RuntimeError as e:
        raise RuntimeError(f"{e}{_newer_hint(sch)}") from None


def _newer_hint(sch: Path) -> str:
    """A schematic saved by a newer KiCad than the installed kicad-cli cannot be read: say so and what to do."""
    import re
    import subprocess
    m = re.search(r"\(version (\d{8})\)", sch.read_text(encoding="utf-8", errors="replace")[:400])
    try:
        cli = subprocess.run(["kicad-cli", "version"], capture_output=True, text=True, timeout=30).stdout.strip()
    except Exception:
        return ""
    if not m or not cli[:1].isdigit() or int(m.group(1)[:4]) <= 2016 + int(cli.split(".")[0]):
        return ""
    return (f" — the file was saved by a newer KiCad (format {m.group(1)}) than this kicad-cli ({cli}). "
            "In KiCad: File → Export → Netlist…, format KiCad (S-expression), and check that .net file instead")

def review(path: Path | str, mcu_ref: str | None = None, timeout: float | None = None) -> dict:
    """Design-check findings for an existing KiCad design, as a JSON-ready report."""
    from hardforge.eda.checks import run_checks, summarize
    board = load_design(path, timeout)
    findings = run_checks(board, mcu_ref)
    order = ("error", "warning", "info")
    return {"source": str(path), "components": len(board.components), "nets": len(board.nets),
            "mcus": [f"{m.ref} {m.value}" for m in board.mcus()], "summary": summarize(findings),
            "findings": [f.to_dict() for f in sorted(findings, key=lambda f: order.index(f.severity))]}
