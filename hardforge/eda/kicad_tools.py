"""Adapters to real KiCad: `kicad-cli` for headless ERC/DRC/exports and
schematic field writes (e.g. MPNs) directly in .kicad_sch files.
Live board editing goes through the KiCad IPC API (kicad-python, KiCad 9+),
which needs a running KiCad GUI — see `IpcSession`."""
from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from hardforge.eda import sexpr as S


@dataclass
class ToolResult:
    ok: bool
    available: bool
    output: str = ""
    report: Optional[dict] = None


def kicad_cli() -> Optional[str]:
    return shutil.which("kicad-cli")


def _run(args: list[str], timeout: int = 300) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout)


def export_netlist(sch: Path, out: Path, fmt: str = "kicadxml") -> ToolResult:
    exe = kicad_cli()
    if not exe:
        return ToolResult(False, False, "kicad-cli not installed")
    p = _run([exe, "sch", "export", "netlist", "--format", fmt, "-o", str(out), str(sch)])
    return ToolResult(p.returncode == 0, True, p.stdout + p.stderr)


def run_erc(sch: Path, out: Path) -> ToolResult:
    exe = kicad_cli()
    if not exe:
        return ToolResult(False, False, "kicad-cli not installed")
    p = _run([exe, "sch", "erc", "--format", "json", "--severity-all", "-o", str(out), str(sch)])
    rep = json.loads(out.read_text()) if out.exists() else None
    return ToolResult(p.returncode == 0, True, p.stdout + p.stderr, rep)


def run_drc(pcb: Path, out: Path) -> ToolResult:
    exe = kicad_cli()
    if not exe:
        return ToolResult(False, False, "kicad-cli not installed")
    p = _run([exe, "pcb", "drc", "--format", "json", "--schematic-parity", "--severity-all",
              "-o", str(out), str(pcb)])
    rep = json.loads(out.read_text()) if out.exists() else None
    return ToolResult(p.returncode == 0, True, p.stdout + p.stderr, rep)


def export_gerbers(pcb: Path, out_dir: Path) -> ToolResult:
    exe = kicad_cli()
    if not exe:
        return ToolResult(False, False, "kicad-cli not installed")
    out_dir.mkdir(parents=True, exist_ok=True)
    p = _run([exe, "pcb", "export", "gerbers", "-o", str(out_dir) + "/", str(pcb)])
    q = _run([exe, "pcb", "export", "drill", "-o", str(out_dir) + "/", str(pcb)])
    return ToolResult(p.returncode == 0 and q.returncode == 0, True, p.stdout + p.stderr + q.stdout + q.stderr)


def set_symbol_field(sch_path: Path, ref: str, field: str, value: str, backup: bool = True) -> bool:
    """Write/replace a property (e.g. MPN) on the symbol with Reference=ref."""
    text = sch_path.read_text(encoding="utf-8")
    root = S.parse(text)
    changed = False
    for sym in S.children(root, "symbol"):
        props = S.children(sym, "property")
        if not any(len(p) > 2 and str(p[1]) == "Reference" and str(p[2]) == ref for p in props):
            continue
        for p in props:
            if len(p) > 2 and str(p[1]) == field:
                p[2] = value
                changed = True
        if not changed:
            ref_prop = next(p for p in props if str(p[1]) == "Reference")
            new = [S.Sym("property"), field, value]
            new += [c for c in ref_prop[3:] if isinstance(c, list) and S.head(c) == "at"]
            new.append([S.Sym("effects"), [S.Sym("font"), [S.Sym("size"), S.Sym("1.27"), S.Sym("1.27")]],
                        [S.Sym("hide"), S.Sym("yes")]])
            sym.append(new)
            changed = True
    if changed:
        if backup:
            shutil.copy2(sch_path, sch_path.with_suffix(sch_path.suffix + ".bak"))
        sch_path.write_text(S.dumps(root) + "\n", encoding="utf-8")
    return changed


class IpcSession:
    """Thin wrapper over the official kicad-python IPC bindings (KiCad >= 9,
    API server enabled in Preferences > Plugins). Optional dependency."""

    def __init__(self):
        try:
            from kipy import KiCad  # type: ignore
        except ImportError as e:  # pragma: no cover
            raise RuntimeError("pip install kicad-python (and run KiCad with the API server enabled)") from e
        self.kicad = KiCad()

    def board(self):  # pragma: no cover - needs a live KiCad
        return self.kicad.get_board()

    def refill_zones(self):  # pragma: no cover
        b = self.board()
        b.refill_zones()
