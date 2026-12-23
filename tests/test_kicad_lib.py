import pytest

from hardforge.circuit.library import PartDef, default_library
from hardforge.core.model import PinType
from hardforge.eda.kicad_lib import (_norm_name, load_footprint, load_symbol, symbol_dir,
                                     validate_library, validate_part)

needs_kicad = pytest.mark.skipif(symbol_dir() is None, reason="KiCad kütüphaneleri kurulu değil")


def test_norm_name_overbar():
    assert _norm_name("~{RST}") == "nRST"
    assert _norm_name("~") == ""
    assert _norm_name("SUSPEND") != _norm_name("~{SUSPEND}")


@needs_kicad
def test_symbol_pins_and_extends():
    cp = load_symbol("Interface_USB:CP2104")
    assert len(cp.by_number()) == 25
    assert cp.by_number()["9"][0].name == "~{RST}"
    usb = load_symbol("Power_Protection:USBLC6-2SC6")      # extends USBLC6-2P6
    assert usb.extends and len(usb.pins) == 6


@needs_kicad
def test_footprint_pads_and_courtyard():
    fp = load_footprint("Package_SO:SOIC-8_3.9x4.9mm_P1.27mm")
    assert fp.pad_numbers == {str(i) for i in range(1, 9)}
    x0, y0, x1, y1 = fp.courtyard
    assert x1 - x0 > 7 and y1 - y0 > 5


@needs_kicad
def test_catalog_matches_official_libraries():
    res = validate_library(default_library())
    errors = [f.message for fs in res.values() for f in fs if f.severity == "error"]
    assert errors == []


@needs_kicad
def test_detects_wrong_pin_and_missing_symbol():
    bad = PartDef(key="X", symbol="Interface_CAN_LIN:SN65HVD230",
                  footprint="Package_SO:SOIC-8_3.9x4.9mm_P1.27mm", prefix="U",
                  pins=["1 TXD input", "2 GND power_in", "9 FOO passive"])
    codes = [f.code for f in validate_part(bad)]
    assert codes.count("PIN_MISMATCH") == 3          # wrong name, unknown pin, missing pins
    gone = PartDef(key="Y", symbol="Nope:Nothing", footprint="Nope:Nothing", prefix="U", pins=[])
    assert {f.code for f in validate_part(gone)} == {"MISSING_SYMBOL", "MISSING_FOOTPRINT"}


@needs_kicad
def test_pad_mismatch():
    p = PartDef(key="Z", symbol="Interface_CAN_LIN:SN65HVD230",
                footprint="Package_TO_SOT_SMD:SOT-23", prefix="U",
                pins=[f"{i} x passive" for i in range(1, 9)])
    assert any(f.code == "PAD_MISMATCH" and f.severity == "error" for f in validate_part(p))


@needs_kicad
def test_esp32_antenna_courtyard_and_body():
    fp = load_footprint("RF_Module:ESP32-S3-WROOM-1")
    bx0, by0, bx1, by1 = fp.body
    assert round(bx1 - bx0, 1) == 18.0 and round(by1 - by0, 1) == 25.5
    x0, y0, x1, y1 = fp.courtyard              # courtyard includes the antenna clearance
    assert x1 - x0 > 40 and len(fp.courtyard_segments) >= 8
    assert fp.mount == "SMD"                   # EP thermal vias are not THT parts


@needs_kicad
def test_usb_c_shield_is_tht():
    fp = load_footprint("Connector_USB:USB_C_Receptacle_HRO_TYPE-C-31-M-12")
    assert fp.mount == "SMD+THT" and fp.tht_pads == {"SH"}


def test_arc_courtyard_counts():
    """A coin-cell holder's courtyard is mostly arcs: the box must reach their crown, not just their ends."""
    from hardforge.eda.kicad_lib import arc_points, load_footprint
    pts = arc_points((-1, 0), (0, 1), (1, 0))
    assert max(y for _, y in pts) == pytest.approx(1, abs=1e-6) and pts[0] == pytest.approx((-1, 0))
    bb = load_footprint("Battery:BatteryHolder_Keystone_3034_1x20mm").courtyard
    assert bb[1] < -10.4 and bb[3] > 10.4


@needs_kicad
def test_unnamed_official_pins_need_a_source():
    """The relay's symbol has no pin names, so the catalog's went unchecked: the coil was on the contacts' pads."""
    relay = default_library().parts["SRD-05VDC-SL-C"]
    assert {p.name: p.number for p in relay.pins} == {"COM": "1", "A1": "2", "NO": "3", "NC": "4", "A2": "5"}
    assert {f.code for f in validate_part(relay)} == {"PIN_ALIAS"}
    assert "PIN_UNVERIFIED" in {f.code for f in validate_part(relay.model_copy(update={"pins_source": ""}))}
