"""CAD package: everything a user takes home besides the fab files, in one zip.

    <name>-cad.zip
      kicad/      <name>.kicad_pro / .kicad_sch / .kicad_pcb (routed) / .kicad_dru — opens in KiCad 9
      3d/         <name>.step (mechanical CAD), <name>.glb (web viewers), top/bottom renders (PNG)
      docs/       schematic PDF, board PDF (copper + silk per layer)
      exchange/   ODB++ (.zip), IPC-2581 (.xml), netlist (KiCad, OrCAD, SPICE)

Every export is produced by kicad-cli from the routed board. Each one is best effort: a failure
becomes a warning and the rest of the package is still written. Footprints whose 3D model is not in
the installed KiCad library (`kicad-packages3d`) are listed, since the STEP then lacks their body.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import zipfile
from pathlib import Path

RENDER_VIEWS = {"top": "-30,0,20", "bottom": "-30,0,20"}


def _cli(*args: str, timeout: int = 600, xvfb: bool = False) -> subprocess.CompletedProcess:
    cmd = ["kicad-cli", *args]
    if xvfb:
        cmd = ["xvfb-run", "-a", *cmd]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def _can_render() -> bool:
    import os
    return bool(os.environ.get("DISPLAY")) or shutil.which("xvfb-run") is not None


def package(pcb: Path, sch: Path, out_dir: Path, name: str | None = None, renders: bool = True) -> dict:
    """Write <out_dir>/<name>-cad/ and <out_dir>/<name>-cad.zip from a routed board and its schematic."""
    pcb, sch, out_dir = Path(pcb), Path(sch), Path(out_dir)
    name = name or pcb.name.removesuffix(".kicad_pcb").removesuffix(".routed")
    root = out_dir / f"{name}-cad"
    if root.exists():
        shutil.rmtree(root)
    dirs = {k: root / k for k in ("kicad", "3d", "docs", "exchange")}
    for d in dirs.values():
        d.mkdir(parents=True, exist_ok=True)
    files, warnings = {}, []

    # KiCad project with one consistent base name (the routed board becomes the project's board)
    k = dirs["kicad"]
    shutil.copy(pcb, k / f"{name}.kicad_pcb")
    shutil.copy(sch, k / f"{name}.kicad_sch")
    for ext in (".kicad_pro", ".kicad_dru"):
        src = pcb.with_suffix(ext)
        if src.exists():
            shutil.copy(src, k / f"{name}{ext}")
    files["kicad"] = sorted(p.name for p in k.iterdir())
    board = k / f"{name}.kicad_pcb"

    def run(key: str, out: Path, *args: str, xvfb: bool = False):
        try:
            r = _cli(*args, xvfb=xvfb)
        except (subprocess.TimeoutExpired, FileNotFoundError) as e:
            warnings.append({"type": "EXPORT_FAILED", "what": key, "detail": type(e).__name__})
            return None
        if r.returncode != 0 or not out.exists():
            warnings.append({"type": "EXPORT_FAILED", "what": key,
                             "detail": (r.stderr or r.stdout).strip()[-300:]})
            return None
        files[key] = str(out.relative_to(root))
        return r

    step = dirs["3d"] / f"{name}.step"
    r = run("step", step, "pcb", "export", "step", "--subst-models", "--force", "-o", str(step), str(board))
    if r is not None:
        missing = sorted(set(re.findall(r"Could not add 3D model for (\S+?)\.", r.stdout + r.stderr)))
        if missing:
            warnings.append({"type": "MODEL_MISSING", "refs": missing,
                             "fix": "bu footprint'lerin 3D modeli KiCad kütüphanesinde yok; STEP'te gövdeleri eksik"})
    glb = dirs["3d"] / f"{name}.glb"
    run("glb", glb, "pcb", "export", "glb", "--subst-models", "--include-tracks", "--include-pads",
        "--include-zones", "--include-silkscreen", "--include-soldermask", "--force", "-o", str(glb), str(board))
    if renders and _can_render():
        for side, rot in RENDER_VIEWS.items():
            png = dirs["3d"] / f"{name}-{side}.png"
            run(f"render_{side}", png, "pcb", "render", "-o", str(png), "--width", "1600", "--height", "1100",
                "--side", side, "--rotate", rot, "--perspective", "--quality", "high", "--background", "opaque",
                str(board), xvfb=True)

    sch_pdf = dirs["docs"] / f"{name}-schematic.pdf"
    run("schematic_pdf", sch_pdf, "sch", "export", "pdf", "-o", str(sch_pdf), str(k / f"{name}.kicad_sch"))
    tmp = root / "_pdf"                    # multipage mode takes -o as a directory and names the file itself
    if run("board_pdf", tmp, "pcb", "export", "pdf", "--mode-multipage", "-l",
           "F.Cu,B.Cu,F.Silkscreen,B.Silkscreen,F.Fab,Edge.Cuts", "--common-layers", "Edge.Cuts",
           "-o", str(tmp), str(board)) is not None:
        got = next(iter(sorted(tmp.glob("*.pdf"))), None)
        if got:
            pcb_pdf = dirs["docs"] / f"{name}-board.pdf"
            shutil.move(got, pcb_pdf)
            files["board_pdf"] = str(pcb_pdf.relative_to(root))
        else:
            files.pop("board_pdf", None)
            warnings.append({"type": "EXPORT_FAILED", "what": "board_pdf", "detail": "no PDF written"})
        shutil.rmtree(tmp, ignore_errors=True)

    odb = dirs["exchange"] / f"{name}-odb.zip"
    run("odb", odb, "pcb", "export", "odb", "-o", str(odb), str(board))
    ipc = dirs["exchange"] / f"{name}-ipc2581.xml"
    run("ipc2581", ipc, "pcb", "export", "ipc2581", "--bom-col-mfg-pn", "MPN", "-o", str(ipc), str(board))
    for fmt, ext in (("kicadsexpr", "net"), ("orcadpcb2", "orcad.net"), ("spice", "cir")):
        out = dirs["exchange"] / f"{name}.{ext}"
        run(f"netlist_{fmt}", out, "sch", "export", "netlist", "--format", fmt, "-o", str(out),
            str(k / f"{name}.kicad_sch"))

    zpath = out_dir / f"{name}-cad.zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(root.rglob("*")):
            if p.is_file():
                z.write(p, f"{name}-cad/{p.relative_to(root)}")
    failed = [w for w in warnings if w["type"] == "EXPORT_FAILED"]
    return {"zip": str(zpath), "dir": str(root), "files": files, "warnings": warnings,
            "size_mb": round(zpath.stat().st_size / 1e6, 2),
            "status": "ok" if not warnings else ("partial" if failed else "ok_with_warnings")}
