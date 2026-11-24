"""BM1 (ESP32-S3 CAN/OBD2) — schematic acceptance checks from docs/benchmarks/BM1_esp32s3_can.md."""
from pathlib import Path

import pytest

from hardforge.circuit.compiler import compile_design
from hardforge.eda import kicad_cli
from hardforge.eda.checks import run_checks
from hardforge.eda.kicad_lib import symbol_dir
from hardforge.eda.kicad_sch import write_schematic

DESIGN = Path(__file__).resolve().parents[1] / "examples/bm1_esp32s3_can/design/bm1.design.yaml"


def _parts(cd, key):
    return [p for p in cd.parts.values() if p.part == key]


def test_bm1_compiles_without_findings():
    cd = compile_design(DESIGN)
    assert cd.ok, [i.message for i in cd.issues]
    assert [f.message for f in run_checks(cd.board) if f.severity == "error"] == []


def test_bm1_has_every_subsystem_of_the_reference():
    cd = compile_design(DESIGN)
    b = cd.board
    for key in ("ESP32-S3-WROOM-1", "CP2104", "LMR36510", "SN65HVD230", "USB_C_16P", "USBLC6-2SC6",
                "NUP2105L", "SS110", "SMAJ24A", "Fuse_1206", "Screw_Terminal_01x05_3.5", "SolderJumper_2_Open"):
        assert _parts(cd, key), key
    assert len(_parts(cd, "MMBT3904")) == 2                       # auto-program transistors
    assert len(_parts(cd, "SW_Push_TL3342")) == 2                 # BOOT + EN
    # buck feedback divider gives 3.3 V: VOUT = 1.0 V * (1 + 100k / 43.2k)
    fb = {p.value for p in cd.parts.values() if p.instance == "buck" and p.key in ("RFBT", "RFBB")}
    assert fb == {"100k", "43.2k"} and abs(1.0 * (1 + 100 / 43.2) - 3.3) < 0.02
    # USB-C sink: both CC pins to GND through 5.1k
    cc = [p for p in cd.parts.values() if p.instance == "usb" and p.key.startswith("RCC")]
    assert len(cc) == 2 and all(p.value == "5.1k" for p in cc)
    # CAN pins reach the transceiver, CANH/CANL reach the connector
    term = _parts(cd, "Screw_Terminal_01x05_3.5")[0].ref
    xcvr = _parts(cd, "SN65HVD230")[0].ref
    for net, pin in (("CANH", "4"), ("CANL", "5")):
        refs = {(n.ref, n.pin) for n in b.nets[net].nodes}
        assert (term, pin) in refs and xcvr in {r for r, _ in refs}
    assert b.net_of(_parts(cd, "SN65HVD230")[0].ref, "D").name == "CAN_TX"


@pytest.mark.skipif(not (kicad_cli.available() and symbol_dir()), reason="kicad-cli yok")
def test_bm1_schematic_erc_clean_and_roundtrip(tmp_path):
    cd = compile_design(DESIGN)
    sch = tmp_path / "bm1.kicad_sch"
    write_schematic(cd, sch)
    assert [v for v in kicad_cli.erc(sch) if v["type"] != "lib_symbol_issues"] == []
    assert kicad_cli.roundtrip(cd.board, sch) == []
