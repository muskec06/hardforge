"""Schematic writer benchmark on KiCad's bundled demo projects.

For each demo: netlist the original with kicad-cli, re-draw it with HardForge,
then run ERC on the re-drawn sheet and compare its connectivity with the
original netlist. Usage: python3 tools/sch_benchmark.py [out_dir] [demo ...]
"""
from __future__ import annotations

import json
import shutil
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hardforge.eda import kicad_cli  # noqa: E402
from hardforge.eda.netlist_to_sch import redraw  # noqa: E402

DEMOS = Path("/usr/share/kicad/demos")
DEFAULT = ["ecc83/ecc83-pp.kicad_sch", "pic_programmer/pic_programmer.kicad_sch",
           "stickhub/StickHub.kicad_sch", "interf_u/interf_u.kicad_sch",
           "royalblue54L_feather/RoyalBlue54L-Feather.kicad_sch", "video/video.kicad_sch",
           "kit-dev-coldfire-xilinx_5213/kit-dev-coldfire-xilinx_5213.kicad_sch"]
# library-table / version noise, not electrical (project-local libraries are not copied)
IGNORE = {"lib_symbol_issues", "lib_symbol_mismatch", "footprint_link_issues"}


def run(rel: str, out_dir: Path) -> dict:
    src = DEMOS / rel
    t = time.time()
    work = out_dir / src.parent.name
    work.mkdir(parents=True, exist_ok=True)
    out = work / (src.stem + ".kicad_sch")
    pro = src.with_suffix(".kicad_pro")
    if pro.exists():                      # same ERC rule set / severities as the original project
        shutil.copy(pro, work / pro.name)
    imp, res = redraw(src, out)
    base = Counter(f"{v['severity']}:{v['type']}" for v in kicad_cli.erc(src) if v["type"] not in IGNORE)
    viol = [v for v in kicad_cli.erc(out) if v["type"] not in IGNORE]
    rt = kicad_cli.roundtrip(imp.board, out)
    kicad_cli.export_svg(out, out_dir / "svg")
    return {"demo": rel.split("/")[0], "parts": len(imp.parts), "nets": len(imp.board.nets),
            "blocks": len(imp.design.blocks), "paper": res.sheet, "skipped": imp.skipped,
            "erc": dict(Counter(f"{v['severity']}:{v['type']}" for v in viol)), "erc_original": dict(base),
            "erc_examples": [v["description"] + " | " + "; ".join(i["description"] for i in v["items"][:2])
                             for v in viol[:6]],
            "roundtrip": [f.message for f in rt][:6], "roundtrip_n": len(rt),
            "warnings": res.warnings[:5], "seconds": round(time.time() - t, 1)}


def main() -> int:
    out_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("out/sch_benchmark")
    demos = sys.argv[2:] or DEFAULT
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    for rel in demos:
        try:
            rows.append(run(rel, out_dir))
        except Exception as e:      # report and continue
            rows.append({"demo": rel.split("/")[0], "error": f"{type(e).__name__}: {e}"})
        r = rows[-1]
        print(f"{r['demo']:32} " + (f"HATA {r['error']}" if "error" in r else
              f"{r['parts']:4} parça {r['nets']:4} net {r['paper']}  ERC {sum(r['erc'].values()):3} "
              f"(orijinal {sum(r['erc_original'].values()):2})  "
              f"eşlik farkı {r['roundtrip_n']}  atlanan {len(r['skipped'])}  {r['seconds']}s"))
    (out_dir / "report.json").write_text(json.dumps(rows, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
