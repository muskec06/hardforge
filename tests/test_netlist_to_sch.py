"""Writer benchmark on KiCad's bundled demos: the re-drawn schematic must connect
exactly the same pins as the original and be ERC clean (same project rules)."""
import shutil
from pathlib import Path

import pytest

from hardforge.eda import kicad_cli
from hardforge.eda.netlist_to_sch import hierarchy_files, redraw

DEMOS = Path("/usr/share/kicad/demos")
needs = pytest.mark.skipif(not (kicad_cli.available() and DEMOS.is_dir()), reason="kicad-cli / kicad-demos yok")
IGNORE = {"lib_symbol_issues", "lib_symbol_mismatch", "footprint_link_issues"}


@needs
def test_hierarchy_ignores_unrelated_projects():
    files = hierarchy_files(DEMOS / "royalblue54L_feather/RoyalBlue54L-Feather.kicad_sch")
    assert files and not any("nfc_antenna" in str(f) for f in files)


@needs
@pytest.mark.parametrize("rel", ["ecc83/ecc83-pp.kicad_sch", "pic_programmer/pic_programmer.kicad_sch",
                                 "stickhub/StickHub.kicad_sch"])
def test_redraw_demo_matches_original(rel, tmp_path):
    src = DEMOS / rel
    shutil.copy(src.with_suffix(".kicad_pro"), tmp_path / src.with_suffix(".kicad_pro").name)
    out = tmp_path / src.name
    imp, res = redraw(src, out)
    assert imp.skipped == []
    assert kicad_cli.roundtrip(imp.board, out) == []
    assert [v for v in kicad_cli.erc(out) if v["type"] not in IGNORE] == []
