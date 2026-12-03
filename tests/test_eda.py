from hardforge.core.model import PinRef, PinType
from hardforge.eda import sexpr as S
from hardforge.eda.checks import run_checks
from hardforge.eda.kicad_netlist import _parse_sexpr
from hardforge.eda.kicad_tools import set_symbol_field
from hardforge.eda.pinmap import build_pinmap, render_header


def codes(findings, sev=None):
    return {f.code for f in findings if sev is None or f.severity == sev}


# ---------------------------------------------------------------- sexpr
def test_sexpr_roundtrip():
    src = '(kicad_sch (version 20250114) (symbol (property "Reference" "U1" (at 1 2 0)) (property "Value" "a \\"q\\""))))'
    tree = S.parse(src[:-1])
    again = S.parse(S.dumps(tree))
    assert again == tree
    sym = S.child(tree, "symbol")
    assert S.children(sym, "property")[1][2] == 'a "q"'


def test_sexpr_netlist_format():
    text = """(export (version "E")
      (components (comp (ref "U1") (value "STM32F103C8T6") (libsource (lib "x") (part "STM32F103C8Tx")))
                  (comp (ref "R1") (value "10k")))
      (nets (net (code "1") (name "/SIG") (node (ref "U1") (pin "15") (pinfunction "PA5") (pintype "bidirectional"))
                                          (node (ref "R1") (pin "1") (pintype "passive")))))"""
    b = _parse_sexpr(text)
    assert b.components["U1"].lib_part == "STM32F103C8Tx"
    assert b.net_of("U1", "PA5").short == "SIG"
    assert b.nets["/SIG"].nodes[0].type == PinType.BIDIR


def test_set_symbol_field(tmp_path):
    f = tmp_path / "a.kicad_sch"
    f.write_text('(kicad_sch (symbol (lib_id "Device:R") (property "Reference" "R1" (at 0 0 0)) (property "Value" "10k")))')
    assert set_symbol_field(f, "R1", "MPN", "RC0603FR-0710KL")
    tree = S.parse(f.read_text())
    props = {p[1]: p[2] for p in S.children(S.child(tree, "symbol"), "property")}
    assert props["MPN"] == "RC0603FR-0710KL"
    assert (tmp_path / "a.kicad_sch.bak").exists()
    assert set_symbol_field(f, "R1", "MPN", "OTHER")
    assert not set_symbol_field(f, "R99", "MPN", "x")


# ---------------------------------------------------------------- netlist + checks
def test_thermostat_loads(thermo_board):
    b = thermo_board
    assert len(b.components) == 17
    assert [m.ref for m in b.mcus()] == ["U1"]
    assert b.find_net("GND").is_ground and b.find_net("+3V3").is_power


def test_thermostat_baseline_findings(thermo_board):
    f = run_checks(thermo_board, "U1")
    assert codes(f, "error") == set()
    assert codes(f, "warning") == {"NET_SINGLE_NODE", "DECOUPLING_LOW"}


def test_missing_pullup_detected(thermo_board):
    del thermo_board.components["R1"]
    net = thermo_board.nets["/I2C1_SCL"]
    net.nodes = [n for n in net.nodes if n.ref != "R1"]
    assert "I2C_NO_PULLUP" in codes(run_checks(thermo_board, "U1"), "error")


def test_missing_flyback_detected(thermo_board):
    for net in thermo_board.nets.values():
        net.nodes = [n for n in net.nodes if n.ref != "D1"]
    del thermo_board.components["D1"]
    assert "NO_FLYBACK_DIODE" in codes(run_checks(thermo_board, "U1"), "error")


def test_pin_mux_error_when_i2c_on_wrong_pin(thermo_board):
    # move SCL from PB6 to PA5 (PA5 has no I2C function)
    scl = thermo_board.nets["/I2C1_SCL"]
    for n in scl.nodes:
        if n.ref == "U1":
            n.pin, n.function = "15", "PA5"
    relay = thermo_board.nets["/RELAY_CTRL"]
    relay.nodes = [n for n in relay.nodes if n.ref != "U1"]
    f = run_checks(thermo_board, "U1")
    mux = [x for x in f if x.code == "PIN_MUX"]
    assert mux and "PB6" in mux[0].message


def test_i2c_address_conflict(thermo_board):
    from hardforge.core.model import Component
    thermo_board.components["U9"] = Component(ref="U9", value="TMP102")
    for net, pin, fn in (("/I2C1_SCL", "1", "SCL"), ("/I2C1_SDA", "6", "SDA"), ("GND", "4", "ADD0")):
        thermo_board.nets[net].nodes.append(PinRef(ref="U9", pin=pin, function=fn))
    assert "I2C_ADDR_CONFLICT" in codes(run_checks(thermo_board, "U1"), "error")
    # strap ADD0 to V+ -> 0x49, conflict disappears
    thermo_board.nets["GND"].nodes = [n for n in thermo_board.nets["GND"].nodes if n.ref != "U9"]
    thermo_board.nets["+3V3"].nodes.append(PinRef(ref="U9", pin="4", function="ADD0"))
    assert "I2C_ADDR_CONFLICT" not in codes(run_checks(thermo_board, "U1"))


def test_supply_out_of_range(thermo_board):
    for net in thermo_board.nets.values():
        for n in list(net.nodes):
            if n.ref == "U2" and n.function == "V+":
                net.nodes.remove(n)
                thermo_board.nets["+5V"].nodes.append(n)
    assert "SUPPLY_OUT_OF_RANGE" in codes(run_checks(thermo_board, "U1"), "error")


# ---------------------------------------------------------------- pin map
def test_pinmap_roles(thermo_board):
    pm = build_pinmap(thermo_board, "U1")
    assert pm.by_symbol("I2C1_SCL").peripheral == "I2C1"
    assert pm.by_symbol("UART2_TX").role == "uart_tx" and pm.by_symbol("UART2_TX").peripheral == "USART2"
    assert pm.by_symbol("RELAY_CTRL").role == "gpio_out"
    assert [(d.ref, d.address) for d in pm.devices] == [("U2", 0x48)]
    assert not pm.problems


def test_header_compiles(thermo_board, tmp_path):
    import shutil
    import subprocess
    from hardforge.firmware.builders import VHAL
    pm = build_pinmap(thermo_board, "U1")
    (tmp_path / "board_pins.h").write_text(render_header(pm, "test"))
    (tmp_path / "t.c").write_text('#include "board_pins.h"\nint main(void){return PIN_RELAY_CTRL.num == 5 && '
                                  'DEV_U2_TMP102_ADDR == 0x48 && BOARD_I2C1 == 1 ? 0 : 1;}\n')
    cc = shutil.which("cc") or shutil.which("gcc")
    if not cc:
        import pytest
        pytest.skip("no C compiler")
    exe = tmp_path / "t"
    subprocess.run([cc, "-Wall", "-Werror", f"-I{VHAL / 'include'}", f"-I{tmp_path}", str(tmp_path / "t.c"),
                    "-o", str(exe)], check=True)
    assert subprocess.run([str(exe)]).returncode == 0


ESP_I2C = """
name: esp_i2c
board: {layers: 2}
blocks:
  mcu: {block: esp32c3_module, ports: {VDD: +3V3, GND: GND}}
  a:   {block: bme280_i2c,     ports: {VDD: +3V3, GND: GND}}
  b:   {block: bme280_i2c,     params: {pullups: false}, ports: {VDD: +3V3, GND: GND}}
connections:
  I2C0_SCL: [mcu.IO4, a.SCL, BSCL]
  I2C0_SDA: [mcu.IO5, a.SDA, BSDA]
"""


def test_gpio_matrix_i2c_bus_is_known(tmp_path):
    # ESP32 I2C goes through the GPIO matrix: devices are on a bus (no orphan warning), and the
    # address check runs per set of shared lines
    from hardforge.circuit.compiler import compile_design
    p = tmp_path / "e.design.yaml"
    p.write_text(ESP_I2C.replace(", BSCL", ", b.SCL").replace(", BSDA", ", b.SDA"))
    found = codes(run_checks(compile_design(p).board))
    assert "I2C_DEVICE_ORPHAN" not in found and "I2C_ADDR_CONFLICT" in found       # both at 0x76
    p.write_text(ESP_I2C.replace("{pullups: false}", "{pullups: true}").replace(", BSCL", "").replace(", BSDA", "")
                 + "  I2C1_SCL: [mcu.IO6, b.SCL]\n  I2C1_SDA: [mcu.IO7, b.SDA]\n")
    found = codes(run_checks(compile_design(p).board))
    assert "I2C_DEVICE_ORPHAN" not in found and "I2C_ADDR_CONFLICT" not in found   # two separate buses


def test_netlist_pin_function_of_both_kicad_versions():
    """KiCad 10 netlists write a pin's function as '<name>_<number>' (PA2_9, K_1); KiCad 9 wrote the name."""
    from hardforge.eda.kicad_netlist import _function
    assert _function("PA2_9", "9") == "PA2" and _function("K_1", "1") == "K"
    assert _function("PA2", "9") == "PA2" and _function("SW_1", "2") == "SW_1" and _function("_1", "1") == "_1"
    assert _function(None, "1") == ""
