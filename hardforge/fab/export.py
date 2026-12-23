"""M3.2 manufacturing outputs: Gerber + Excellon drill (zipped), JLCPCB BOM and CPL, plus an acceptance check.

Everything is produced by kicad-cli from the routed board, so the files match what KiCad itself would plot.
The check is independent of KiCad's plotter: it re-reads the generated files and compares them against the
board (layer set, drill hits vs. holes on the board, minimum drill vs. the fab profile, BOM↔CPL designators).
"""
from __future__ import annotations

import csv
import re
import subprocess
import zipfile
from collections import defaultdict
from pathlib import Path

from hardforge.eda import kicad_cli
from hardforge.eda import sexpr as S
from hardforge.fab.rotation import jlc_place

# KiCad layer → protel extension (kicad-cli default naming, JLCPCB's expected set for 2 layers)
LAYERS = {"F.Cu": "gtl", "B.Cu": "gbl", "F.Paste": "gtp", "B.Paste": "gbp", "F.Silkscreen": "gto",
          "B.Silkscreen": "gbo", "F.Mask": "gts", "B.Mask": "gbs", "Edge.Cuts": "gm1"}
REQUIRED = ("gtl", "gbl", "gts", "gbs", "gm1")         # without these a fab rejects the order
PASSIVE_PREFIX = ("R", "C", "L", "FB")                 # JLC matches these by value + package; no MPN needed


def board_layers(pcb: Path) -> dict[str, str]:
    """LAYERS plus the board's inner copper layers (In1.Cu → g1, ...: kicad-cli's protel names)."""
    inner = re.findall(r'\(\d+ "(In(\d+)\.Cu)"', Path(pcb).read_text()[:20000])
    return {**LAYERS, **{name: f"g{n}" for name, n in inner}}


def _run(*args: str) -> None:
    r = subprocess.run(["kicad-cli", *args], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"kicad-cli {' '.join(args[:3])}: {r.stderr.strip() or r.stdout.strip()}")


def _footprints(pcb: Path) -> list[dict]:
    """ref, value, footprint name, MPN/LCSC fields, side, hole count for every footprint on the board."""
    tree = S.parse(pcb.read_text())
    out = []
    for fp in S.children(tree, "footprint"):
        props = {str(p[1]): str(p[2]) for p in S.children(fp, "property") if len(p) > 2}
        attr = S.child(fp, "attr")
        flags = {str(a) for a in attr[1:]} if attr else set()
        holes = sum(1 for pad in S.children(fp, "pad") if S.child(pad, "drill") is not None)
        out.append({"ref": props.get("Reference", ""), "value": props.get("Value", ""),
                    "footprint": str(fp[1]).split(":")[-1], "mpn": props.get("MPN", ""),
                    "lcsc": props.get("LCSC", "") or props.get("LCSC Part #", ""),
                    "side": "Bottom" if S.value(fp, "layer") == "B.Cu" else "Top",
                    "skip_pos": "exclude_from_pos_files" in flags, "skip_bom": "exclude_from_bom" in flags,
                    "holes": holes})
    return out


def _board_holes(pcb: Path) -> int:
    tree = S.parse(pcb.read_text())
    return len(S.children(tree, "via")) + sum(f["holes"] for f in _footprints(pcb))


def _drill_hits(files: list[Path]) -> tuple[int, list[float]]:
    """Hit count and tool diameters (mm) of Excellon files."""
    hits, tools = 0, []
    for f in files:
        for line in f.read_text().splitlines():
            m = re.match(r"T\d+C([\d.]+)", line)
            if m:
                tools.append(float(m.group(1)))
            elif re.match(r"X-?[\d.]+Y-?[\d.]+", line):          # a hit, or a slot "X..Y..G85X..Y.."
                hits += 1
    return hits, tools


def _outline_mm(gm1: Path) -> tuple[float, float]:
    """Width × height of the Edge.Cuts Gerber (format 4.6, mm) — an independent read of the board outline."""
    xs, ys = [], []
    for m in re.finditer(r"^X(-?\d+)Y(-?\d+)(?:I-?\d+J-?\d+)?D0[12]", gm1.read_text(), re.M):
        xs.append(int(m.group(1)) / 1e6)
        ys.append(int(m.group(2)) / 1e6)
    return (round(max(xs) - min(xs), 3), round(max(ys) - min(ys), 3)) if xs else (0.0, 0.0)


def gerbers(pcb: Path, out: Path) -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    _run("pcb", "export", "gerbers", "-o", str(out), "-l", ",".join(board_layers(pcb)), "--subtract-soldermask",
         str(pcb))
    _run("pcb", "export", "drill", "-o", str(out), "--format", "excellon", "--excellon-units", "mm",
         "--excellon-zeros-format", "decimal", "--excellon-oval-format", "alternate",
         "--excellon-separate-th", "--generate-map", "--map-format", "gerberx2", str(pcb))
    return sorted(p for p in out.iterdir() if p.is_file())


def cpl(pcb: Path, out: Path, lcsc: dict[str, str] | None = None) -> list[dict]:
    """JLCPCB pick-and-place: Designator, Mid X, Mid Y, Layer, Rotation (KiCad absolute coordinates,
    origin and rotation corrected to JLCPCB's drawing of the part — lcsc: {ref: LCSC number}; rows carry
    `_verified` / `_footprint` for the check)."""
    raw = out.with_suffix(".kicad.csv")
    _run("pcb", "export", "pos", "-o", str(raw), "--format", "csv", "--units", "mm", "--side", "both", str(pcb))
    rows = []
    with raw.open() as f:
        for r in csv.DictReader(f):
            side = "Top" if r["Side"].lower() == "top" else "Bottom"
            x, y, rot, ok = jlc_place(r.get("Package", ""), (lcsc or {}).get(r["Ref"], ""), float(r["PosX"]),
                                      float(r["PosY"]), float(r["Rot"]), side)
            rows.append({"Designator": r["Ref"], "Mid X": f"{x:.4f}mm",
                         "Mid Y": f"{y:.4f}mm", "Layer": side, "Rotation": f"{rot:g}",
                         "_verified": ok, "_footprint": r.get("Package", "")})
    raw.unlink()
    _write_csv(out, ["Designator", "Mid X", "Mid Y", "Layer", "Rotation"], rows)
    return rows


LCSC_RX = re.compile(r"^C\d{2,9}$")
LIBRARY_LCSC = Path(__file__).resolve().parents[1] / "library" / "lcsc.csv"   # shared map; a design's own map wins


def load_lcsc(path: Path | None) -> dict[tuple[str, str], str]:
    """LCSC map: CSV with Comment (value or MPN), Footprint, LCSC Part # — the BOM's own columns, so the
    `<name>-lcsc-todo.csv` the export writes can be filled in and used as is. Empty LCSC cells are skipped.
    Key (comment, footprint); an empty Footprint matches any footprint."""
    if not path or not Path(path).exists():
        return {}
    out = {}
    with Path(path).open(newline="") as f:
        for r in csv.DictReader(f):
            c, lc = (r.get("Comment") or "").strip(), (r.get("LCSC Part #") or r.get("LCSC") or "").strip()
            if c and lc:
                out[(c, (r.get("Footprint") or "").strip())] = lc
    return out


def _lookup(m: dict, comment: str, footprint: str) -> str:
    return m.get((comment, footprint)) or m.get((comment, ""), "")


def bom(fps: list[dict], out: Path, lcsc_map: dict | None = None) -> list[dict]:
    """JLCPCB BOM: one line per (value, footprint, MPN, LCSC) group; LCSC from the board's field,
    else from the design's LCSC map (by MPN, then value)."""
    groups: dict[tuple, list[str]] = defaultdict(list)
    m = lcsc_map or {}
    for f in fps:
        if not f["skip_bom"] and f["ref"]:
            lc = f["lcsc"] or (f["mpn"] and _lookup(m, f["mpn"], f["footprint"])) or _lookup(m, f["value"], f["footprint"])
            groups[(f["value"], f["footprint"], f["mpn"], lc)].append(f["ref"])
    rows = []
    for (val, fp, mpn, lcsc), refs in sorted(groups.items(), key=lambda kv: _ref_key(kv[1][0])):
        refs.sort(key=_ref_key)
        rows.append({"Comment": mpn or val, "Designator": ",".join(refs), "Footprint": fp,
                     "LCSC Part #": lcsc, "Quantity": len(refs)})
    _write_csv(out, ["Comment", "Designator", "Footprint", "LCSC Part #", "Quantity"], rows)
    return rows


def _ref_key(ref: str):
    m = re.match(r"([A-Za-z_#]+)(\d*)", ref)
    return (m.group(1), int(m.group(2) or 0)) if m else (ref, 0)


def _write_csv(path: Path, cols: list[str], rows: list[dict]) -> None:
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def export(pcb: Path, out_dir: Path, fab: dict | None = None, drc: bool = True, lcsc: Path | None = None) -> dict:
    """Write <name>-gerbers.zip, <name>-bom.csv, <name>-cpl.csv into out_dir and check them.
    lcsc: the design's LCSC map (load_lcsc); lines still without a number go to <name>-lcsc-todo.csv.

    Status: ok (orderable), needs_attention (orderable as bare PCB, assembly needs input), failed.
    """
    pcb, out_dir = Path(pcb), Path(out_dir)
    name = pcb.name.removesuffix(".kicad_pcb").removesuffix(".routed")
    gdir = out_dir / f"{name}-gerbers"
    files = gerbers(pcb, gdir)
    lmap = board_layers(pcb)
    zpath = out_dir / f"{name}-gerbers.zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for f in files:
            if f.suffix.lower() in (".drl",) or f.suffix.lower().lstrip(".") in lmap.values():
                z.write(f, f.name)
    fps = _footprints(pcb)
    bom_rows = bom(fps, out_dir / f"{name}-bom.csv", {**load_lcsc(LIBRARY_LCSC), **load_lcsc(lcsc)})
    cpl_rows = cpl(pcb, out_dir / f"{name}-cpl.csv",
                   {d: r["LCSC Part #"] for r in bom_rows for d in r["Designator"].split(",")})

    errors, warnings = [], []
    exts = {f.suffix.lower().lstrip(".") for f in files if f.stat().st_size > 0}
    for e in REQUIRED + tuple(v for k, v in lmap.items() if k.startswith("In")):
        if e not in exts:
            errors.append({"type": "GERBER_MISSING", "layer": e})
    gm1 = next((f for f in files if f.suffix.lower() == ".gm1"), None)
    outline = _outline_mm(gm1) if gm1 else (0.0, 0.0)
    if min(outline) <= 0:
        errors.append({"type": "OUTLINE_EMPTY"})
    drills = [f for f in files if f.suffix.lower() == ".drl"]
    hits, tools = _drill_hits(drills)
    holes = _board_holes(pcb)
    if hits != holes:
        errors.append({"type": "DRILL_MISMATCH", "hits": hits, "holes": holes})
    min_hole = (fab or {}).get("rules", {}).get("min_through_hole_diameter")
    if tools and min_hole and min(tools) < min_hole - 1e-6:
        errors.append({"type": "DRILL_TOO_SMALL", "min": min(tools), "fab_min": min_hole})

    placed = {r["Designator"] for r in cpl_rows}
    in_bom = {d for r in bom_rows for d in r["Designator"].split(",")}
    pos_expected = {f["ref"] for f in fps if not f["skip_pos"] and not f["skip_bom"]}
    if pos_expected - placed:
        errors.append({"type": "CPL_MISSING", "refs": sorted(pos_expected - placed, key=_ref_key)})
    if placed - in_bom:
        errors.append({"type": "BOM_MISSING", "refs": sorted(placed - in_bom, key=_ref_key)})
    todo = out_dir / f"{name}-lcsc-todo.csv"
    no_lcsc = [r for r in bom_rows if not r["LCSC Part #"]]
    if no_lcsc:
        _write_csv(todo, ["Comment", "Footprint", "LCSC Part #", "Designator"], no_lcsc)
        warnings.append({"type": "LCSC_MISSING", "lines": len(no_lcsc), "of": len(bom_rows), "todo": str(todo),
                         "fix": f"fill in the LCSC Part # column of {todo.name} and save it next to the design "
                                f"as <design>.lcsc.csv (or pass it with --lcsc)"})
    elif todo.exists():
        todo.unlink()
    bad_lc = [r["LCSC Part #"] for r in bom_rows if r["LCSC Part #"] and not LCSC_RX.match(r["LCSC Part #"])]
    if bad_lc:
        errors.append({"type": "LCSC_FORMAT", "values": bad_lc, "fix": "an LCSC number starts with C, e.g. C123456"})
    no_mpn = sorted((f["ref"] for f in fps if not f["mpn"] and not f["skip_bom"]
                     and not _ref_key(f["ref"])[0] in PASSIVE_PREFIX), key=_ref_key)
    if no_mpn:
        warnings.append({"type": "MPN_MISSING", "refs": no_mpn})
    unv = sorted((r["Designator"] for r in cpl_rows if not r["_verified"]), key=_ref_key)
    if unv:
        warnings.append({"type": "CPL_ROTATION_UNVERIFIED", "refs": unv,
                         "footprints": sorted({r["_footprint"] for r in cpl_rows if not r["_verified"]}),
                         "fix": "not in the rotation table or on the bottom side: check it in the JLC placement preview"})

    report = {"files": {"gerbers": str(zpath), "bom": str(out_dir / f"{name}-bom.csv"),
                        "cpl": str(out_dir / f"{name}-cpl.csv")},
              "layers": sorted(exts & set(lmap.values())), "drill": {"hits": hits, "holes": holes,
              "tools_mm": sorted(set(tools))}, "outline_mm": list(outline), "bom_lines": len(bom_rows), "placements": len(cpl_rows)}
    if drc:
        d = kicad_cli.pcb_drc(pcb)
        n_err = sum(1 for v in d["violations"] if v.get("severity") == "error")
        report["drc"] = {"errors": n_err, "unconnected": len(d["unconnected_items"]),
                         "parity": len(d["schematic_parity"])}
        if n_err or d["unconnected_items"] or d["schematic_parity"]:
            errors.append({"type": "DRC", **report["drc"]})
    report["errors"], report["warnings"] = errors, warnings
    blocking = [w for w in warnings if w["type"] != "CPL_ROTATION_UNVERIFIED"]
    report["status"] = "failed" if errors else ("needs_attention" if blocking else "ok")
    return report
