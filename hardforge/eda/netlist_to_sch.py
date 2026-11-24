"""Re-draw an existing KiCad design with HardForge's schematic writer.

Input: a KiCad netlist (kicadsexpr) plus the embedded symbols of the source
schematic(s). Used (1) to import existing projects and (2) as a writer
benchmark: the re-drawn schematic must be ERC clean and connect exactly the
same pins as the original.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Optional

from hardforge.eda import sexpr as S
from hardforge.eda.kicad_netlist import _parse_sexpr


@dataclass
class _Part:
    ref: str
    instance: str
    key: str
    part: str
    symbol: str
    footprint: str
    value: str
    uuid: str = ""


@dataclass
class ImportedDesign:
    design: SimpleNamespace
    board: object
    parts: dict[str, _Part]
    no_connects: list[str] = field(default_factory=list)
    symbols: dict[str, list] = field(default_factory=dict)
    titles: dict[str, str] = field(default_factory=dict)
    skipped: list[str] = field(default_factory=list)


def hierarchy_files(root_sch: Path) -> list[Path]:
    """Root sheet + every sub-sheet file it references (recursively). Other .kicad_sch files
    in the folder (separate projects, examples) are ignored."""
    root_sch = Path(root_sch)
    seen: list[Path] = []
    todo = [root_sch]
    while todo:
        f = todo.pop(0).resolve()
        if f in seen or not f.exists():
            continue
        seen.append(f)
        tree = S.parse(f.read_text(encoding="utf-8"))
        for sh in S.children(tree, "sheet"):
            for prop in S.children(sh, "property"):
                if str(prop[1]) in ("Sheetfile", "Sheet file"):
                    todo.append(f.parent / str(prop[2]))
    return seen


def embedded_symbols(sch_files: list[Path]) -> dict[str, list]:
    out: dict[str, list] = {}
    for f in sch_files:
        tree = S.parse(Path(f).read_text(encoding="utf-8"))
        for sym in S.children(S.child(tree, "lib_symbols") or [], "symbol"):
            out.setdefault(str(sym[1]), copy.deepcopy(sym))
    return out


def instance_symbols(sch_files: list[Path]) -> dict[str, str]:
    """ref -> embedded symbol key (lib_name when the symbol was modified, else lib_id),
    read from every placed symbol instance (all hierarchical paths)."""
    out: dict[str, str] = {}
    for f in sch_files:
        tree = S.parse(Path(f).read_text(encoding="utf-8"))
        for sym in S.children(tree, "symbol"):
            key = S.value(sym, "lib_name") or S.value(sym, "lib_id")
            inst = S.child(sym, "instances")
            for proj in S.children(inst or [], "project"):
                for path in S.children(proj, "path"):
                    ref = S.value(path, "reference")
                    if ref and not ref.startswith("#"):
                        out.setdefault(ref, key)
    return out


def _block_id(sheet_names: str) -> str:
    s = sheet_names.strip("/") or "root"
    return s.replace("/", "_").replace(" ", "_")


def import_netlist(net_text: str, symbols: dict[str, list], name: str = "imported",
                   ref_keys: Optional[dict[str, str]] = None) -> ImportedDesign:
    tree = S.parse(net_text)
    board = _parse_sexpr(net_text)
    parts: dict[str, _Part] = {}
    order: list[str] = []
    titles: dict[str, str] = {}
    skipped: list[str] = []
    for comp in S.children(S.child(tree, "components") or [], "comp"):
        ref = S.value(comp, "ref")
        src = S.child(comp, "libsource")
        lib_id = f"{S.value(src, 'lib')}:{S.value(src, 'part')}" if src else ""
        if ref_keys and ref_keys.get(ref) in symbols:
            lib_id = ref_keys[ref]
        if lib_id not in symbols:
            skipped.append(f"{ref} ({lib_id})")
            board.components.pop(ref, None)
            continue
        sp = S.child(comp, "sheetpath")
        names = S.value(sp, "names", "/") if sp else "/"
        blk = _block_id(names)
        if blk not in titles:
            order.append(blk)
            titles[blk] = names if names != "/" else "/ (kök sayfa)"
        parts[ref] = _Part(ref, blk, ref, lib_id, lib_id, S.value(comp, "footprint"), S.value(comp, "value"))
    # drop nodes of parts we could not draw, so the comparison stays fair
    for net in board.nets.values():
        net.nodes = [n for n in net.nodes if n.ref in parts]
    ncs = [f"{n.ref}.{n.pin}" for net in board.nets.values() if len(net.nodes) == 1 for n in net.nodes]
    design = SimpleNamespace(name=name, description=f"{name} (HardForge yeniden çizimi)",
                             blocks={b: SimpleNamespace(block=b) for b in order})
    return ImportedDesign(design, board, parts, ncs, symbols, titles, skipped)


def redraw(project_sch: Path, out: Path) -> tuple[ImportedDesign, object]:
    """Netlist the source with kicad-cli, re-draw it with SchematicWriter."""
    import subprocess
    import tempfile
    from hardforge.eda.kicad_sch import SchematicWriter
    project_sch = Path(project_sch)
    with tempfile.TemporaryDirectory() as td:
        net = Path(td) / "src.net"
        subprocess.run(["kicad-cli", "sch", "export", "netlist", "--format", "kicadsexpr",
                        "-o", str(net), str(project_sch)], capture_output=True, text=True)
        text = net.read_text(encoding="utf-8")
    sheets = hierarchy_files(project_sch)
    imp = import_netlist(text, embedded_symbols(sheets), project_sch.stem, instance_symbols(sheets))
    writer = SchematicWriter(imp, title=project_sch.stem, symbol_source=imp.symbols, block_titles=imp.titles)
    result = writer.write(Path(out))
    return imp, result
