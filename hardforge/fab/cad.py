"""CAD package: everything a user takes home besides the fab files, in one zip.

    <name>-cad.zip
      kicad/      <name>.kicad_pro / .kicad_sch / .kicad_pcb (routed) / .kicad_dru — opens in KiCad 10+ (the routed board is saved by KiCad 10)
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
from hardforge.fab.export import board_layers

RENDER_VIEWS = {"top": "-30,0,20", "bottom": "-30,0,20"}


def _cli(*args: str, timeout: int = 600, xvfb: bool = False) -> subprocess.CompletedProcess:
    cmd = ["kicad-cli", *args]
    if xvfb:
        cmd = ["xvfb-run", "-a", *cmd]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def _can_render() -> bool:
    import os
    return bool(os.environ.get("DISPLAY")) or shutil.which("xvfb-run") is not None


def _model_root() -> Path | None:
    import os
    for v in ("KICAD9_3DMODEL_DIR", "KICAD8_3DMODEL_DIR"):
        if os.environ.get(v) and Path(os.environ[v]).is_dir():
            return Path(os.environ[v])
    d = Path("/usr/share/kicad/3dmodels")
    return d if d.is_dir() else None


def substitute_models(board: Path) -> list[dict]:
    """Point footprints whose 3D model file is missing from the KiCad library at a sibling model with the same
    body: same package name up to the exposed-pad suffix (QFN-48-1EP_7x7mm_P0.5mm_EP5.6x5.6mm → …_EP5.15x5.15mm).
    The pad size under the body does not show in 3D. Edits the board file in place; returns what was swapped."""
    root = _model_root()
    if root is None:
        return []
    text = Path(board).read_text(encoding="utf-8")
    out, done = [], {}
    for m in re.finditer(r'\(model "(\$\{KICAD\d*_3DMODEL_DIR\}/([^"/]+\.3dshapes)/([^"/]+)\.(step|wrl))"', text):
        full, libdir, stem, _ = m.groups()
        if full in done or (root / libdir / f"{stem}.step").exists() or (root / libdir / f"{stem}.wrl").exists():
            continue
        base = re.split(r"_EP[\d.]+x[\d.]+mm", stem)[0]
        if base == stem:
            continue
        cands = sorted(p for p in (root / libdir).glob(f"{base}_EP*.step") if "ThermalVias" not in p.name)
        if not cands:
            continue
        new = full.rsplit("/", 1)[0] + "/" + cands[0].name
        done[full] = new
        out.append({"from": f"{stem}", "to": cands[0].stem})
    for a, b in done.items():
        text = text.replace(f'(model "{a}"', f'(model "{b}"')
    if done:
        Path(board).write_text(text, encoding="utf-8")
    return out


def _sexpr_end(text: str, i: int) -> int:
    """Index just past the s-expression that opens at text[i] == '('."""
    depth, quoted = 0, False
    for j in range(i, len(text)):
        c = text[j]
        if c == '"' and text[j - 1] != "\\":
            quoted = not quoted
        elif not quoted:
            depth += c == "("
            depth -= c == ")"
            if depth == 0:
                return j + 1
    return len(text)


def placeholder_models(board: Path, model_dir: Path) -> list[dict]:
    """Footprints whose 3D model is missing from the KiCad library (after substitute_models) get a box with the
    footprint's body outline and the part's height (parts.yaml height_mm, else the package maximum, else
    2 mm), written as STEP to model_dir and referenced through ${KIPRJMOD}. Edits the board in place."""
    from hardforge.circuit.library import default_library
    from hardforge.eda.kicad_lib import load_footprint
    from hardforge.fab.stepbox import write_box
    from hardforge.place.height import height
    root = _model_root()
    if root is None:
        return []
    text = Path(board).read_text(encoding="utf-8")
    by_fp = {}
    for pd in default_library().parts.values():
        by_fp.setdefault(pd.footprint, pd)
    out, done, edits = [], {}, []
    for m in re.finditer(r'\(footprint "([^"]+)"', text):
        fp_id, end = m.group(1), _sexpr_end(text, m.start())
        body = text[m.start():end]
        mm = re.search(r'\(model "\$\{KICAD\d*_3DMODEL_DIR\}/([^"/]+\.3dshapes)/([^"/]+)\.(?:step|wrl)"', body)
        if not mm or (root / mm.group(1) / f"{mm.group(2)}.step").exists() \
                or (root / mm.group(1) / f"{mm.group(2)}.wrl").exists():
            continue
        stem = mm.group(2)
        if stem not in done:
            try:
                x0, y0, x1, y1 = load_footprint(fp_id).body
            except Exception:
                continue
            h = height(by_fp.get(fp_id), fp_id)
            src = "library" if h is not None else "default"
            h = h if h is not None else 2.0
            write_box(Path(model_dir) / f"{stem}.step", x0, -y1, x1, -y0, h, stem)
            done[stem] = True
            out.append({"footprint": fp_id, "size_mm": [round(x1 - x0, 2), round(y1 - y0, 2), h], "height": src})
        i = m.start() + mm.start()
        edits.append((i, m.start() + _sexpr_end(body, mm.start()),
                      f'(model "${{KIPRJMOD}}/{Path(model_dir).name}/{stem}.step"\n'
                      "\t\t\t(offset (xyz 0 0 0))\n\t\t\t(scale (xyz 1 1 1))\n\t\t\t(rotate (xyz 0 0 0))\n\t\t)"))
    for a, b, new in reversed(edits):
        text = text[:a] + new + text[b:]
    if edits:
        Path(board).write_text(text, encoding="utf-8")
    return out


def tint_glb(path: Path, rgb=(0.13, 0.13, 0.14)) -> int:
    """KiCad's GLB leaves 3D-model bodies without a material (web viewers draw them white). Give those
    primitives a matte dark plastic; returns how many were tinted."""
    import json
    import struct
    data = Path(path).read_bytes()
    if data[:4] != b"glTF":
        return 0
    jlen = struct.unpack("<I", data[12:16])[0]
    doc = json.loads(data[20:20 + jlen])
    rest = data[20 + jlen:]
    mats = doc.setdefault("materials", [])
    idx = len(mats)
    mats.append({"name": "hf_body", "pbrMetallicRoughness": {"baseColorFactor": [*rgb, 1.0], "metallicFactor": 0.0,
                                                             "roughnessFactor": 0.7}, "doubleSided": True})
    n = 0
    for m in doc.get("meshes", []):
        for prim in m.get("primitives", []):
            if "material" not in prim:
                prim["material"] = idx
                n += 1
    if not n:
        return 0
    js = json.dumps(doc, separators=(",", ":")).encode()
    js += b" " * ((4 - len(js) % 4) % 4)                 # chunks are 4-byte aligned (JSON pads with spaces)
    body = struct.pack("<I", len(js)) + b"JSON" + js + rest
    Path(path).write_bytes(b"glTF" + struct.pack("<II", 2, 12 + len(body)) + body)
    return n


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
    subs = substitute_models(board)
    if subs:
        warnings.append({"type": "MODEL_SUBSTITUTED", "models": subs,
                         "fix": "no 3D model for this footprint in the KiCad library; a sibling model with the same body was used"})
    boxes = placeholder_models(board, k / "3dmodels")
    if boxes:
        files["kicad"] = sorted(p.name for p in k.iterdir())
        warnings.append({"type": "MODEL_PLACEHOLDER", "models": boxes,
                         "fix": "no 3D model for this footprint in the KiCad library; a box with its body outline "
                                "and height stands in (kicad/3dmodels)"})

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
                             "fix": "no 3D models for these footprints in the KiCad library; their bodies are missing from the STEP"})
    glb = dirs["3d"] / f"{name}.glb"
    run("glb", glb, "pcb", "export", "glb", "--subst-models", "--include-tracks", "--include-pads",
        "--include-zones", "--include-silkscreen", "--include-soldermask", "--force", "-o", str(glb), str(board))
    if glb.exists():
        try:
            tint_glb(glb)
        except Exception as e:                       # cosmetic: the file is still valid without it
            warnings.append({"type": "GLB_TINT", "detail": str(e)})
    if renders and _can_render():
        for side, rot in RENDER_VIEWS.items():
            png = dirs["3d"] / f"{name}-{side}.png"
            run(f"render_{side}", png, "pcb", "render", "-o", str(png), "--width", "1600", "--height", "1100",
                "--side", side, "--rotate", rot, "--perspective", "--quality", "high", "--background", "opaque",
                str(board), xvfb=True)

    sch_pdf = dirs["docs"] / f"{name}-schematic.pdf"
    run("schematic_pdf", sch_pdf, "sch", "export", "pdf", "-o", str(sch_pdf), str(k / f"{name}.kicad_sch"))
    tmp = root / "_pdf"
    if run("board_pdf", tmp, "pcb", "export", "pdf", "--mode-multipage", "-l",
           ",".join(["F.Cu", *[k for k in board_layers(board) if k.startswith("In")], "B.Cu",
                     "F.Silkscreen", "B.Silkscreen", "F.Fab", "Edge.Cuts"]), "--common-layers", "Edge.Cuts",
           "-o", str(tmp), str(board)) is not None:
        # KiCad 9 takes -o as a directory and names the file; KiCad 10 writes the file at -o itself
        got = tmp if tmp.is_file() else next(iter(sorted(tmp.glob("*.pdf"))), None)
        if got:
            pcb_pdf = dirs["docs"] / f"{name}-board.pdf"
            shutil.move(got, pcb_pdf)
            files["board_pdf"] = str(pcb_pdf.relative_to(root))
        else:
            files.pop("board_pdf", None)
            warnings.append({"type": "EXPORT_FAILED", "what": "board_pdf", "detail": "no PDF written"})
        if tmp.is_dir():
            shutil.rmtree(tmp, ignore_errors=True)
        elif tmp.exists():
            tmp.unlink()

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
