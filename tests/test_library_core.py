"""Faz C core blocks: every block compiles, calcs give datasheet-consistent numbers, ERC is clean."""
from pathlib import Path

import pytest

from hardforge import calc
from hardforge.circuit.compiler import compile_design

DATA = Path(__file__).parent / "data"


@pytest.fixture(scope="module")
def wave1():
    return compile_design(DATA / "core_wave1.design.yaml")


def test_wave1_compiles_without_issues(wave1):
    assert [str(i) for i in wave1.issues] == []


def test_wave1_calcs(wave1):
    c = {k: {e["fn"]: e for e in v} for k, v in wave1.calcs.items()}
    assert c["ina"]["shunt.design"]["set"] == {"r_shunt": "120m"}
    assert c["di1"]["opto.input"]["set"] == {"r_in": "2.2k"}
    assert c["buck5"]["buck.inductor"]["result"]["l_std"] == "6.8uH"
    assert c["sw"]["mosfet.lowside"]["warnings"] == []


def test_wave1_netlist(wave1):
    by_net = {n: {(p.ref, p.function) for p in net.nodes} for n, net in wave1.board.nets.items()}
    dir_net = next(v for k, v in by_net.items() if k.endswith("RS485_DIR"))
    funcs = {f for _, f in dir_net}
    assert {"DE", "nRE"} <= funcs


def test_ldo_thermal_warns_on_overload():
    r = calc.run("ldo.thermal", {"vin_max": 5, "vout": 3.3, "iout": 0.5, "theta_ja": 250})
    assert r["warnings"] and r["iout_thermal_max"] == pytest.approx(0.176, rel=0.01)


def test_opto_input_splits_power():
    r = calc.run("opto.input", {"vin_max": 30, "vin_min": 15})
    assert r["r_in"] == 2 * r["r_half"] and r["p_r_each"] < 0.125 and r["i_f_min"] >= 3e-3


EXAMPLES = Path(__file__).parents[1] / "hardforge" / "library" / "examples"


@pytest.mark.parametrize("name", ["gateway", "rp2040_logger", "esp32c3_tracker", "plc_node",
                                  "truck_can_node", "motor_driver", "imu_powerpath"])
def test_flagship_examples_compile_clean(name):
    cd = compile_design(EXAMPLES / f"{name}.design.yaml")
    assert [str(i) for i in cd.issues] == []


def test_g431_fdcan_avoids_boot0_pin():
    cd = compile_design(EXAMPLES / "gateway.design.yaml")
    pins = {n: {p.function for p in cd.board.nets[n].nodes if p.ref == "U2"} for n in ("FDCAN_TX", "FDCAN_RX")}
    assert pins == {"FDCAN_TX": {"PA12"}, "FDCAN_RX": {"PA11"}}
    boot0 = next(net for n, net in cd.board.nets.items() if n.endswith("/mcu/BOOT0"))
    assert {p.function for p in boot0.nodes} == {"PB8", ""}


def test_rp2040_same_name_pins_all_connected():
    cd = compile_design(EXAMPLES / "rp2040_logger.design.yaml")
    iovdd = [p for p in cd.board.nets["+3V3"].nodes if p.function == "IOVDD"]
    assert len(iovdd) == 6
    dvdd = next(net for n, net in cd.board.nets.items() if n.endswith("/mcu/1V1"))
    assert sum(p.function == "DVDD" for p in dvdd.nodes) == 2
    adc_pin = {p.function for p in cd.board.nets["I2C_SDA"].nodes if p.ref == "U2"}
    assert adc_pin <= {f"GPIO{n}" for n in (0, 4, 8, 12, 16, 20, 24, 28)}


@pytest.mark.parametrize("path", [DATA / "core_wave1.design.yaml", EXAMPLES / "gateway.design.yaml",
                                  EXAMPLES / "rp2040_logger.design.yaml", EXAMPLES / "esp32c3_tracker.design.yaml"])
def test_block_placement_rules_are_valid(path):
    from hardforge.place import spec as pspec
    cd = compile_design(path)
    errors = [f.message for f in pspec.validate(pspec.build_spec(cd), cd) if f.severity == "error"]
    assert errors == []


def test_wave2_calcs():
    r = calc.run("charger.prog", {"i_chg": 0.5})
    assert r["r_prog"] == 2000 and r["i_chg_actual"] == pytest.approx(0.5)
    r = calc.run("drv.ilim", {"i_trip": 2})
    assert r["r_ilim"] == 33000 and r["i_trip_actual"] <= 2


@pytest.mark.slow
@pytest.mark.parametrize("name", sorted(p.stem for p in (EXAMPLES.parent / "blocks").glob("*.yaml")))
def test_every_block_passes_the_gate_with_erc(name):
    from hardforge.agent.blockcheck import check_block
    r = check_block((EXAMPLES.parent / "blocks" / f"{name}.yaml").read_text())
    assert r["ok"] and r["warnings"] == 0, [c for c in r["checks"] if not c["ok"]]


@pytest.mark.parametrize("name", ["rs232_max3232", "current_loop_4_20ma", "rtc_ds3231m", "current_hall_acs722"])
def test_wave3_blocks_pass_the_gate(name):
    from hardforge.agent.blockcheck import check_block
    r = check_block((EXAMPLES.parent / "blocks" / f"{name}.yaml").read_text(), erc=False)
    assert r["ok"] and r["warnings"] == 0, [c for c in r["checks"] if not c["ok"]]


WAVE4 = """
name: wave4
blocks:
  pwr_in: {block: conn_power_2pin, ports: {VIN: +5V, GND: GND}}
  ldo:    {block: ldo_ap2112k, ports: {VIN: +5V, VOUT: +3V3, GND: GND}}
  mcu:    {block: stm32g431_min, ports: {VDD: +3V3, GND: GND}}
  flash:  {block: spi_flash_w25q128, ports: {VCC: +3V3, GND: GND}}
  ntc:    {block: ntc_input, ports: {VREF: +3V3, GND: GND}}
  key:    {block: button_input, ports: {VCC: +3V3, GND: GND}}
connections:
  F_CS:   [mcu.PA4, flash.CS]
  F_SCK:  [mcu.@SPI1_SCK, flash.SCK]
  F_MOSI: [mcu.@SPI1_MOSI, flash.MOSI]
  F_MISO: [mcu.@SPI1_MISO, flash.MISO]
  T_IN:   [mcu.@ADC12_IN1, ntc.AIN]
  KEY:    [mcu.PB0, key.OUT]
"""


def test_wave4_blocks_wire_to_an_mcu(tmp_path):
    p = tmp_path / "w4.design.yaml"
    p.write_text(WAVE4)
    cd = compile_design(p)
    assert cd.ok, [i.message for i in cd.issues if i.severity == "error"]
    assert cd.pin_assignments["mcu.@SPI1_SCK"] == "PA5"



L433 = """
name: l433
blocks:
  pwr_in: {block: conn_power_2pin, ports: {VIN: +5V, GND: GND}}
  ldo:    {block: ldo_ap2112k, ports: {VIN: +5V, VOUT: +3V3, GND: GND}}
  mcu:    {block: stm32l433_min, ports: {VDD: +3V3, GND: GND}}
  flash:  {block: spi_flash_w25q128, ports: {VCC: +3V3, GND: GND}}
  ntc:    {block: ntc_input, ports: {VREF: +3V3, GND: GND}}
  can:    {block: canfd_tcan332, ports: {VCC: +3V3, GND: GND}}
  bus:    {block: terminal_3pin_lv, ports: {P3: GND}}
connections:
  CANH:   [can.CANH, bus.P1]
  CANL:   [can.CANL, bus.P2]
  F_CS:   [mcu.PA4, flash.CS]
  F_SCK:  [mcu.@SPI1_SCK, flash.SCK]
  F_MOSI: [mcu.@SPI1_MOSI, flash.MOSI]
  F_MISO: [mcu.@SPI1_MISO, flash.MISO]
  T_IN:   [mcu.@ADC1_IN5, ntc.AIN]
  CAN_TX: [mcu.@CAN1_TX, can.TXD]
  CAN_RX: [mcu.@CAN1_RX, can.RXD]
"""


def test_l433_function_pins_and_optional_crystal(tmp_path):
    p = tmp_path / "l433.design.yaml"
    p.write_text(L433)
    cd = compile_design(p)
    assert cd.ok, [i.message for i in cd.issues if i.severity == "error"]
    pa = cd.pin_assignments
    assert (pa["mcu.@SPI1_SCK"], pa["mcu.@ADC1_IN5"], pa["mcu.@CAN1_TX"], pa["mcu.@CAN1_RX"]) == \
        ("PA5", "PA0", "PA12", "PA11")
    crystal = [h for h in cd.hints if h.instance == "mcu" and ("Y" in str(h.data) or "C_X" in str(h.data))]
    assert not crystal                                                  # hse off: the crystal's rules go too


G031 = """
name: g031
blocks:
  pwr_in: {block: conn_power_2pin, ports: {VIN: +5V, GND: GND}}
  ldo:    {block: ldo_ap2112k, ports: {VIN: +5V, VOUT: +3V3, GND: GND}}
  mcu:    {block: stm32g031_min, ports: {VDD: +3V3, GND: GND}}
  flash:  {block: spi_flash_w25q128, ports: {VCC: +3V3, GND: GND}}
  ntc:    {block: ntc_input, ports: {VREF: +3V3, GND: GND}}
  temp:   {block: tmp102_i2c, ports: {VCC: +3V3, GND: GND}}
  dbg:    {block: header_uart_swd, ports: {GND: GND}}
connections:
  F_CS:   [mcu.PA4, flash.CS]
  F_SCK:  [mcu.@SPI1_SCK, flash.SCK]
  F_MOSI: [mcu.@SPI1_MOSI, flash.MOSI]
  F_MISO: [mcu.@SPI1_MISO, flash.MISO]
  T_IN:   [mcu.@ADC1_IN0, ntc.AIN]
  SCL:    [mcu.@I2C1_SCL, temp.SCL]
  SDA:    [mcu.@I2C1_SDA, temp.SDA]
  DBG_TX: [mcu.@USART2_TX, dbg.RX]
  DBG_RX: [mcu.@USART2_RX, dbg.TX]
  NRST:   [mcu.NRST, dbg.NRST]
  SWDIO:  [mcu.@SWDIO, dbg.SWDIO]
  SWCLK:  [mcu.@SWCLK, dbg.SWCLK]
"""


def test_g031_function_pins(tmp_path):
    p = tmp_path / "g031.design.yaml"
    p.write_text(G031)
    cd = compile_design(p)
    assert cd.ok, [i.message for i in cd.issues if i.severity == "error"]
    pa = cd.pin_assignments
    assert pa["mcu.@SPI1_SCK"] in ("PA1", "PA5", "PB3") and pa["mcu.@ADC1_IN0"] == "PA0"
    assert pa["mcu.@SWDIO"] == "PA13" and pa["mcu.@I2C1_SCL"] in ("PA9/PA11", "PB6", "PB8")
    # first fit gave SPI1_MOSI the only USART2_TX pin (PA2); the matching moves SPI1_MOSI elsewhere
    assert pa["mcu.@USART2_TX"] == "PA2" and pa["mcu.@SPI1_MOSI"] != "PA2"


C6 = """
name: c6
blocks:
  usb:   {block: usb_c_device, ports: {VBUS: VBUS, GND: GND}}
  ldo:   {block: ldo_ap2112k, ports: {VIN: VBUS, VOUT: +3V3, GND: GND}}
  mcu:   {block: esp32c6_module, ports: {VDD: +3V3, GND: GND}}
  rh:    {block: sht31_i2c, ports: {VDD: +3V3, GND: GND}}
  ntc:   {block: ntc_input, ports: {VREF: +3V3, GND: GND}}
  key:   {block: button_input, ports: {VCC: +3V3, GND: GND}}
  led:   {block: status_led, ports: {GND: GND}}
connections:
  USB_DP:  [usb.DP, mcu.@USB_DP]
  USB_DN:  [usb.DN, mcu.@USB_DN]
  I2C_SDA: [mcu.IO6, rh.SDA]
  I2C_SCL: [mcu.IO7, rh.SCL]
  T_IN:    [mcu.@ADC1_CH0, ntc.AIN]
  KEY:     [mcu.IO2, key.OUT]
  LED:     [mcu.IO21, led.CTRL]
"""


def test_c6_usb_and_adc_pins(tmp_path):
    p = tmp_path / "c6.design.yaml"
    p.write_text(C6)
    cd = compile_design(p)
    assert cd.ok, [i.message for i in cd.issues if i.severity == "error"]
    pa = cd.pin_assignments
    assert (pa["mcu.@USB_DP"], pa["mcu.@USB_DN"], pa["mcu.@ADC1_CH0"]) == ("IO13", "IO12", "IO0")


ETH = """
name: eth
blocks:
  usb:   {block: usb_c_device, ports: {VBUS: VBUS, GND: GND}}
  ldo:   {block: ldo_ap2112k, ports: {VIN: VBUS, VOUT: +3V3, GND: GND}}
  mcu:   {block: stm32g431_min, ports: {VDD: +3V3, GND: GND}}
  eth:   {block: eth_w5500, ports: {VDD: +3V3, GND: GND}}
connections:
  USB_DP:   [usb.DP, mcu.@USB_DP]
  USB_DN:   [usb.DN, mcu.@USB_DM]
  ETH_CS:   [mcu.@SPI1_NSS, eth.CS]
  ETH_SCK:  [mcu.@SPI1_SCK, eth.SCK]
  ETH_MOSI: [mcu.@SPI1_MOSI, eth.MOSI]
  ETH_MISO: [mcu.@SPI1_MISO, eth.MISO]
  ETH_INT:  [mcu.PB0, eth.INT]
  ETH_RST:  [mcu.PB1, eth.RST]
"""


def test_w5500_ethernet_block(tmp_path):
    p = tmp_path / "eth.design.yaml"
    p.write_text(ETH)
    cd = compile_design(p)
    assert cd.ok, [i.message for i in cd.issues if i.severity == "error"]
    nets = {k.split("/")[-1]: {(x.ref, x.function) for x in n.nodes} for k, n in cd.board.nets.items()}
    assert cd.pin_assignments["mcu.@SPI1_SCK"] == "PA5"
    u = next(r for r, p in cd.parts.items() if p.instance == "eth" and r.startswith("U"))
    j = next(r for r, p in cd.parts.items() if p.instance == "eth" and r.startswith("J"))
    # transmit pair: W5500 TXP, its 49.9 R and the MagJack TD+ on one net (also named for diff-pair rules)
    assert {(u, "TXP"), (j, "TD+")} <= nets["ETH_TX_P"] and len(nets["ETH_TX_P"]) == 3
    assert {(u, "RXN"), (j, "RD-")} <= nets["ETH_RX_N"]
    # reserved pins grounded, PMODE = 111, LEDs sunk by the W5500
    assert {(u, f"RSVD_{i}") for i in range(1, 7)} <= nets["GND"]
    assert {(u, "PMODE0"), (u, "PMODE1"), (u, "PMODE2"), (j, "TCT")} <= nets["+3V3"]
    assert {(u, "LINKLED"), (j, "LEDG_K")} == nets["LED_LINK"]



def test_stm32g431_lqfp32_block(tmp_path):
    """stm32g431k_min (LQFP32, 0.8 mm): same peripherals on a subset of pins; PB1 is not on the package."""
    k = ETH.replace("stm32g431_min", "stm32g431k_min")
    p = tmp_path / "k.design.yaml"
    p.write_text(k.replace("[mcu.PB1, eth.RST]", "[mcu.PB6, eth.RST]"))
    cd = compile_design(p)
    assert cd.ok, [i.message for i in cd.issues if i.severity == "error"]
    pa = cd.pin_assignments
    assert pa["mcu.@SPI1_SCK"] in ("PA5", "PB3") and (pa["mcu.@USB_DP"], pa["mcu.@USB_DM"]) == ("PA12", "PA11")
    u = next(r for r, x in cd.parts.items() if x.instance == "mcu" and r.startswith("U"))
    assert cd.parts[u].footprint.endswith("LQFP-32_7x7mm_P0.8mm")
    p.write_text(k)
    assert not compile_design(p).ok

def test_board_net_name_of_block_local_pair():
    from hardforge.route.quality import board_net
    assert board_net("/eth/ETH_TX_P") == "eth_ETH_TX_P" and board_net("USB_DP") == "USB_DP"


RTD = """
name: rtd
blocks:
  ldo:   {block: ldo_ap2112k, ports: {VIN: +5V, VOUT: +3V3, GND: GND}}
  pwr:   {block: conn_power_2pin, ports: {VIN: +5V, GND: GND}}
  mcu:   {block: stm32g431_min, ports: {VDD: +3V3, GND: GND}}
  eth:   {block: eth_w5500, ports: {VDD: +3V3, GND: GND}}
  rtd:   {block: rtd_max31865, params: {rref: 4.3k}, ports: {VDD: +3V3, GND: GND}}
connections:
  SPI_SCK:  [mcu.@SPI1_SCK, eth.SCK, rtd.SCK]
  SPI_MOSI: [mcu.@SPI1_MOSI, eth.MOSI, rtd.MOSI]
  SPI_MISO: [mcu.@SPI1_MISO, eth.MISO, rtd.MISO]
  ETH_CS:   [mcu.@SPI1_NSS, eth.CS]
  RTD_CS:   [mcu.PB2, rtd.CS]
  ETH_INT:  [mcu.PB0, eth.INT]
  ETH_RST:  [mcu.PB1, eth.RST]
"""


def test_max31865_rtd_block_shares_spi(tmp_path):
    p = tmp_path / "rtd.design.yaml"
    p.write_text(RTD)
    cd = compile_design(p)
    assert cd.ok, [i.message for i in cd.issues if i.severity == "error"]
    nets = {k.split("/")[-1]: {(x.ref, x.function) for x in n.nodes} for k, n in cd.board.nets.items()}
    u = next(r for r, p in cd.parts.items() if p.instance == "rtd" and r.startswith("U"))
    rref = next(p for r, p in cd.parts.items() if p.instance == "rtd" and r.startswith("R")
                and "0.1%" in str(p.value))
    assert str(rref.value).startswith("4.3k")                    # PT1000 reference
    assert {(u, "BIAS"), (u, "REFIN+")} <= nets["REF_HI"] and {(u, "REFIN-"), (u, "ISENSOR")} <= nets["REF_LO"]
    assert (u, "FORCE2") in nets["GND"]                            # 2-/4-wire connection
    assert sum(r == u for r, _ in nets["SPI_MISO"]) == 1 and len(nets["SPI_MISO"]) == 3


@pytest.mark.slow
def test_auto_sized_board_grows_until_legal(tmp_path, monkeypatch):
    """When the first area estimate is too small (large edge parts: RJ45, terminal blocks) the flow grows an
    auto-sized board instead of failing. The estimate now fits this board at once, so it is made tight here."""
    from hardforge.eda import kicad_pcb
    from hardforge.place.flow import run
    monkeypatch.setattr(kicad_pcb, "START_UTILISATION", 1.0)       # measured: 42×25 → 45×27 → 49×29 mm
    p = tmp_path / "rtd.design.yaml"
    p.write_text(RTD)
    rep = run(p, tmp_path / "out", verify=False)
    assert rep["fits"] and rep["auto_grow"] and rep["auto_grow"][-1]["legal"]


def test_block_rule_on_a_port_follows_the_bound_net():
    """motor_drv8871's `noisy net: OUT1` is the design net bound to OUT1, not a block-local name."""
    from hardforge.circuit.compiler import Design, compile_design
    cd = compile_design(Design(**{"name": "m", "blocks": {"mot": {"block": "motor_drv8871",
                                                                   "ports": {"OUT1": "MOT_A", "VM": "+12V"}}}}))
    assert [h.data["net"] for h in cd.hints if h.data.get("net") and "U" in str(h.data.get("parts"))] == ["MOT_A"]


BLE_TAG = """
name: ble_tag
board: {layers: 2}
blocks:
  bat:  {block: battery_cr2032,  ports: {VBAT: VBAT, GND: GND}}
  mcu:  {block: nrf52840_module, params: {usb: USB, lfxo: LFXO}, ports: {VDD: VBAT, GND: GND, VBUS: VBUS}}
  sht:  {block: sht31_i2c,       ports: {VDD: VBAT, GND: GND}}
  lora: {block: lora_rfm95w,     params: {band: "915"}, ports: {VDD: VBAT, GND: GND}}
connections:
  I2C_SCL: [mcu.P0.11, sht.SCL]
  I2C_SDA: [mcu.P0.12, sht.SDA]
  SPI_SCK: [mcu.P1.11, lora.SCK]
  SPI_MOSI: [mcu.P1.12, lora.MOSI]
  SPI_MISO: [mcu.P1.13, lora.MISO]
  LORA_CS: [mcu.P1.14, lora.CS]
  LORA_RST: [mcu.P1.15, lora.RESET]
  LORA_DIO0: [mcu.P0.02, lora.DIO0]
"""


def test_nrf52840_lora_coin_cell_blocks(tmp_path):
    p = tmp_path / "tag.design.yaml"
    p.write_text(BLE_TAG.replace("USB", "false").replace("LFXO", "false"))
    cd = compile_design(p)
    assert cd.ok and [i.message for i in cd.issues] == [], [i.message for i in cd.issues]
    nets = {k.split("/")[-1]: {(x.ref, x.function) for x in n.nodes} for k, n in cd.board.nets.items()}
    u = next(r for r, q in cd.parts.items() if q.instance == "mcu" and r.startswith("U"))
    lora = next(q for r, q in cd.parts.items() if q.instance == "lora" and r.startswith("U"))
    assert lora.footprint == "RF_Module:HOPERF_RFM9XW_SMD" and "915" in lora.symbol
    assert {(u, "VDD"), (u, "VDDH")} <= nets["VBAT"]                  # normal-voltage supply
    assert "XL1" not in nets and not any((u, "P0.00") in n for n in nets.values())   # no crystal: P0.00 stays free


def test_lfxo_crystal_and_usb_parts_follow_the_options(tmp_path):
    p = tmp_path / "tag.design.yaml"
    p.write_text(BLE_TAG.replace("USB", "true").replace("LFXO", "true"))
    cd = compile_design(p)
    nets = {k.split("/")[-1]: {(x.ref, x.function) for x in n.nodes} for k, n in cd.board.nets.items()}
    u = next(r for r, q in cd.parts.items() if q.instance == "mcu" and r.startswith("U"))
    y = next(r for r, q in cd.parts.items() if q.instance == "mcu" and r.startswith("Y"))
    assert {(u, "P0.00"), (y, "1")} <= nets["XL1"]
    assert any(r.startswith("C") for r, _ in nets["VBUS"])


def test_round_bodies_and_footprint_keepouts():
    from hardforge.eda.kicad_lib import load_footprint
    bt = load_footprint("Battery:BatteryHolder_MYOUNG_BS-07-A1BJ001_CR2032")
    assert bt.body[3] - bt.body[1] > 20          # the holder's round body is drawn with arcs
    m = load_footprint("RF_Module:Raytac_MDBT50Q")
    assert (-6.2, -7.75, 6.2, -4.0) in m.keepouts   # antenna keep-out is wider than the courtyard


def test_new_blocks_pass_the_gate_without_warnings():
    from hardforge.agent.blockcheck import check_block
    for name in ("nrf52840_module", "lora_rfm95w", "battery_cr2032", "boost_tlv61070a", "load_switch_tps22917",
                 "battery_liion_jst", "header_uart",
                 "imu_lsm6dso", "power_mux_tps2116", "reverse_protection_pmos",
                 "input_protection_ideal_diode", "efuse_tps2660", "buck_lm5164"):
        r = check_block((EXAMPLES.parent / "blocks" / f"{name}.yaml").read_text(), erc=False)
        assert r["ok"] and r["warnings"] == 0, (name, [c for c in r["checks"] if not c["ok"]])


BOOST_NODE = """
name: boost_node
board: {layers: 2}
blocks:
  ldo:   {block: ldo_ap2112k,          params: {vin_max: 4.2}, ports: {VIN: VBAT, VOUT: +3V3, GND: GND}}
  mcu:   {block: esp32c3_module,       ports: {VDD: +3V3, GND: GND}}
  boost: {block: boost_tlv61070a,      params: {vout: VOUT, vin_min: VMIN, vin_max: VMAX}, ports: {VIN: VBAT, VOUT: +5V, GND: GND}}
  psw:   {block: load_switch_tps22917, params: {slew: SLEW}, ports: {VIN: +3V3, VOUT: SENS, GND: GND}}
  sht:   {block: sht31_i2c,            ports: {VDD: SENS, GND: GND}}
connections:
  I2C_SCL:  [mcu.IO4, sht.SCL]
  I2C_SDA:  [mcu.IO5, sht.SDA]
  SENS_ON:  [mcu.IO10, psw.ON]
"""


@pytest.mark.parametrize("vout,rfbb", [("5.0", "52.3k"), ("3.3", "84.5k")])
def test_boost_feedback_and_load_switch_options(tmp_path, vout, rfbb):
    p = tmp_path / "b.design.yaml"
    two_aa = vout == "3.3"                                   # 3.3 V from 2×AA; 5 V from one Li-ion cell
    p.write_text(BOOST_NODE.replace("VOUT,", vout + ",").replace("VMIN", "1.8" if two_aa else "3.0")
                 .replace("VMAX", "3.0" if two_aa else "4.2").replace("SLEW", "false" if two_aa else "true"))
    cd = compile_design(p)
    assert cd.ok and [i.message for i in cd.issues] == [], [i.message for i in cd.issues]
    assert rfbb in {q.value for q in cd.parts.values() if q.instance == "boost"}
    caps = [q for q in cd.parts.values() if q.instance == "psw" and q.value == "1nF"]
    assert len(caps) == (1 if vout == "5.0" else 0)          # CT soft-start capacitor follows `slew`
    u = next(r for r, q in cd.parts.items() if q.instance == "boost" and r.startswith("U"))
    en = next(n for n in cd.board.nets.values() if (u, "EN") in {(x.ref, x.function) for x in n.nodes})
    assert len(en.nodes) == 2                                # unbound EN: only the 1M pull-up to VIN


LIION = """
name: liion
board: {layers: 2}
blocks:
  usb: {block: usb_c_device,          ports: {VBUS: VBUS, GND: GND}}
  chg: {block: liion_charger_mcp73831, ports: {VIN: VBUS, VBAT: VBAT, GND: GND}}
  bat: {block: battery_liion_jst,      params: {plus_pin1: PLUS1}, ports: {VBAT: VBAT, GND: GND}}
  ldo: {block: ldo_ap2112k,            params: {vin_max: 4.2}, ports: {VIN: VBAT, VOUT: +3V3, GND: GND}}
  mcu: {block: esp32c3_module,         ports: {VDD: +3V3, GND: GND}}
  dbg: {block: header_uart,            ports: {GND: GND}}
connections:
  USB_DP: [usb.DP, mcu.IO19]
  USB_DN: [usb.DN, mcu.IO18]
  DBG_TX: ["mcu.IO21/TXD", dbg.TX]
  DBG_RX: ["mcu.IO20/RXD", dbg.RX]
"""


@pytest.mark.parametrize("plus1", [False, True])
def test_liion_connector_polarity_and_uart_header(tmp_path, plus1):
    p = tmp_path / "l.design.yaml"
    p.write_text(LIION.replace("PLUS1", str(plus1).lower()))
    cd = compile_design(p)
    assert cd.ok and [i.message for i in cd.issues] == [], [i.message for i in cd.issues]
    j = [r for r, q in cd.parts.items() if q.instance == "bat" and r.startswith("J")]
    assert len(j) == 1                                       # exactly one connector, whichever polarity
    nets = {k.split("/")[-1]: {(x.ref, x.pin) for x in n.nodes} for k, n in cd.board.nets.items()}
    assert (j[0], "1" if plus1 else "2") in nets["VBAT"] and (j[0], "2" if plus1 else "1") in nets["GND"]
    dbg = next(r for r, q in cd.parts.items() if q.instance == "dbg")
    assert (dbg, "1") in nets["GND"] and dbg + ".4" in cd.no_connects    # VCC unbound → no-connect


PROTECTED = """
name: protected
board: {layers: 2}
blocks:
  usb: {block: usb_c_device,            ports: {VBUS: VBUS, GND: GND}}
  chg: {block: liion_charger_mcp73831,  ports: {VIN: VBUS, VBAT: VBAT, GND: GND}}
  bat: {block: battery_liion_jst,       ports: {VBAT: VBAT_RAW, GND: GND}}
  rev: {block: reverse_protection_pmos, ports: {VIN: VBAT_RAW, VOUT: VBAT, GND: GND}}
  ldo: {block: ldo_ap2112k,             params: {vin_max: 4.2}, ports: {VIN: VBAT, VOUT: +3V3, GND: GND}}
  mcu: {block: esp32c3_module,          ports: {VDD: +3V3, GND: GND}}
  out: {block: terminal_3pin_lv,        ports: {P1: +3V3, P3: GND}}
connections:
  USB_DP: [usb.DP, mcu.IO19]
  USB_DN: [usb.DN, mcu.IO18]
"""


def test_reverse_protection_and_partly_used_terminal(tmp_path):
    p = tmp_path / "r.design.yaml"
    p.write_text(PROTECTED)
    cd = compile_design(p)
    assert cd.ok and [i.message for i in cd.issues] == [], [i.message for i in cd.issues]
    nets = {k.split("/")[-1]: {(x.ref, x.function) for x in n.nodes} for k, n in cd.board.nets.items()}
    q = next(r for r, x in cd.parts.items() if x.instance == "rev" and r.startswith("Q"))
    assert (q, "D") in nets["VBAT_RAW"] and (q, "S") in nets["VBAT"]   # drain to the pack, source to the load
    j = next(r for r, x in cd.parts.items() if x.instance == "out")
    assert j + ".2" in cd.no_connects                                  # unused screw position → no-connect flag
    from hardforge.place.flow import apply_swaps
    pin_nets = {(j, "2"): f"unconnected-({j}-Pin_2-Pad2)", (j, "3"): "GND"}
    apply_swaps(cd, pin_nets, [(j, "2", "3")])                         # the board moved the unused position
    assert j + ".3" in cd.no_connects and j + ".2" not in cd.no_connects
    assert pin_nets == {(j, "2"): "GND", (j, "3"): f"unconnected-({j}-Pin_3-Pad3)"}   # KiCad's per-pin NC name
    apply_swaps(cd, pin_nets, [(j, "2", "3")])                         # a rejected repair round undoes it
    assert j + ".2" in cd.no_connects and pin_nets[(j, "2")] == f"unconnected-({j}-Pin_2-Pad2)"


def test_ideal_diode_input_protection_drops_into_bm1(tmp_path):
    src = (EXAMPLES / "bm1.design.yaml").read_text()
    p = tmp_path / "bm1i.design.yaml"
    p.write_text(src.replace("block: input_protection_auto,", "block: input_protection_ideal_diode,")
                 .replace("board:\n  size: [50, 35]", "board:\n  size: [55, 35]"))
    cd = compile_design(p)
    assert cd.ok and [i.message for i in cd.issues] == [], [i.message for i in cd.issues]
    nets = {k.split("/")[-1]: {(x.ref, x.function) for x in n.nodes} for k, n in cd.board.nets.items()}
    q = next(r for r, x in cd.parts.items() if x.instance == "prot" and r.startswith("Q"))
    u = next(r for r, x in cd.parts.items() if x.instance == "prot" and r.startswith("U"))
    assert {(q, "D"), (u, "CATHODE")} <= nets["VIN_PROT"]          # FET drain and sense pin on the protected rail
    assert {(q, "S"), (u, "ANODE"), (u, "EN")} <= nets["FUSED"]    # source on the input side, always enabled


EFUSE_NODE = """
name: efuse_node
board: {layers: 2}
blocks:
  pin:  {block: terminal_3pin_lv, ports: {P1: VIN_24V, P3: GND}}
  fuse: {block: efuse_tps2660,    params: {i_lim: ILIM}, ports: {VIN: VIN_24V, VOUT: +24V, GND: GND}}
  buck: {block: buck_lmr36510,    params: {vin_min: 18, vin_max: 30, iout: 0.5}, ports: {VIN: +24V, VOUT: +3V3, GND: GND}}
  mcu:  {block: stm32g431k_min,   ports: {VDD: +3V3, GND: GND}}
  can:  {block: canfd_tcan332,    ports: {VCC: +3V3, GND: GND}}
  bus:  {block: terminal_3pin_lv, ports: {P3: GND}}
connections:
  PWR_FAULT: [fuse.FLT, mcu.PA0]
  CAN_TX:    [mcu.PA12, can.TXD]
  CAN_RX:    [mcu.PA11, can.RXD]
  CANH:      [can.CANH, bus.P1]
  CANL:      [can.CANL, bus.P2]
"""


@pytest.mark.parametrize("ilim,rilim", [("1.0", "11.8k"), ("2.0", "5.9k")])
def test_efuse_support_parts_sit_on_rtn_not_gnd(tmp_path, ilim, rilim):
    p = tmp_path / "e.design.yaml"
    p.write_text(EFUSE_NODE.replace("ILIM", ilim))
    cd = compile_design(p)
    assert cd.ok and [i.message for i in cd.issues] == [], [i.message for i in cd.issues]
    vals = {r[:1] + "_" + x.value for r, x in cd.parts.items() if x.instance == "fuse"}
    assert {"R_715k", "R_" + rilim, "R_30.1k", "R_20.5k"} <= vals              # TI SLVSDG2G §10.2 divider
    nets = {k.split("/")[-1]: {(x.ref, x.function) for x in n.nodes} for k, n in cd.board.nets.items()}
    u = next(r for r, x in cd.parts.items() if x.instance == "fuse" and r.startswith("U"))
    rtn = next(v for k, v in nets.items() if (u, "RTN") in v)
    assert (u, "MODE") in rtn and not any(r == u and f == "GND" for r, f in rtn)    # RTN never joins GND
    assert (u, "GND") in nets["GND"] and (u, "nFLT") in nets["PWR_FAULT"]
    assert u + ".7" in cd.no_connects                                            # SHDN: internal pull-up


TRUCK = EFUSE_NODE.replace(
    "  fuse: {block: efuse_tps2660,    params: {i_lim: ILIM}, ports: {VIN: VIN_24V, VOUT: +24V, GND: GND}}\n"
    "  buck: {block: buck_lmr36510,    params: {vin_min: 18, vin_max: 30, iout: 0.5}",
    "  prot: {block: input_protection_auto, params: {tvs: SMAJ58A, i_max: 0.4}, ports: {VIN: VIN_24V, VOUT: +24V, GND: GND}}\n"
    "  buck: {block: buck_lm5164,      params: {vin_max: 60, iout: 0.5}").replace("  PWR_FAULT: [fuse.FLT, mcu.PA0]\n", "")


def test_truck_input_with_lm5164(tmp_path):
    p = tmp_path / "t.design.yaml"
    p.write_text(TRUCK)
    cd = compile_design(p)
    assert cd.ok and [i.message for i in cd.issues] == [], [i.message for i in cd.issues]
    vals = {r[0] + "=" + x.value for r, x in cd.parts.items() if x.instance == "buck"}
    assert {"R=261k", "R=27.4k", "R=143k", "C=56pF"} <= vals                # FB, RON, RA, CB
    assert "SMAJ58A" in {x.part for x in cd.parts.values() if x.instance == "prot"}
    from hardforge.eda.checks import run_checks
    assert not [f for f in run_checks(cd.board) if f.code == "TVS_CLAMP_OVER_RATING"]
    p.write_text(TRUCK.replace("block: buck_lm5164,      params: {vin_max: 60, iout: 0.5}",
                               "block: buck_lmr36510,    params: {vin_min: 18, vin_max: 30, iout: 0.5}"))
    bad = [f for f in run_checks(compile_design(p).board) if f.code == "TVS_CLAMP_OVER_RATING"]
    assert len(bad) == 1 and "65 V" in bad[0].message                  # 94 V clamp in front of a 65 V buck


def test_when_negation():
    from hardforge.circuit.compiler import _truthy
    assert _truthy("!false") and not _truthy("!true") and _truthy("!!1") and _truthy("!")   # "!" + empty param


POWER_PATH = """
name: pp
board: {layers: 2}
blocks:
  usb: {block: usb_c_device,          ports: {VBUS: VBUS, GND: GND}}
  chg: {block: liion_charger_mcp73831, ports: {VIN: VBUS, VBAT: VBAT, GND: GND}}
  bat: {block: battery_liion_jst,      ports: {VBAT: VBAT, GND: GND}}
  pwr: {block: power_mux_tps2116,      ports: {VIN1: VBUS, VIN2: VBAT, VOUT: VSYS, GND: GND}}
  ldo: {block: ldo_ap2112k,            params: {vin_max: 5.25}, ports: {VIN: VSYS, VOUT: +3V3, GND: GND}}
  mcu: {block: esp32c3_module,         ports: {VDD: +3V3, GND: GND}}
  imu: {block: imu_lsm6dso,            params: {pullups: true, addr: ADDR}, ports: {VDD: +3V3, GND: GND}}
  imu2: {block: imu_lsm6dso,           ports: {VDD: +3V3, GND: GND}}
connections:
  USB_DP:  [usb.DP, mcu.@USB_DP]
  USB_DN:  [usb.DN, mcu.@USB_DN]
  I2C_SCL: [mcu.IO4, imu.SCL, imu2.SCL]
  I2C_SDA: [mcu.IO5, imu.SDA, imu2.SDA]
"""


@pytest.mark.parametrize("addr,conflict", [("GND", True), ("VDD", False)])
def test_power_mux_threshold_and_imu_address_strap(tmp_path, addr, conflict):
    from hardforge.eda.checks import run_checks
    p = tmp_path / "pp.design.yaml"
    p.write_text(POWER_PATH.replace("ADDR", addr))
    cd = compile_design(p)
    assert cd.ok
    assert "100k" in {q.value for q in cd.parts.values() if q.instance == "pwr"}   # 1.0 V × (1 + 300k/100k) = 4 V
    nets = {k.split("/")[-1]: {(x.ref, x.function) for x in n.nodes} for k, n in cd.board.nets.items()}
    u = next(r for r, q in cd.parts.items() if q.instance == "pwr" and r.startswith("U"))
    assert {(u, "VIN1"), (u, "MODE")} <= nets["VBUS"] and (u, "VIN2") in nets["VBAT"]   # priority mode on USB
    codes = {f.code for f in run_checks(cd.board)}
    assert ("I2C_ADDR_CONFLICT" in codes) == conflict          # SA0 read through the 0 Ω selection resistor


def test_generic_peripheral_functions_on_gpio_matrix_mcus(tmp_path):
    p = tmp_path / "m.design.yaml"
    p.write_text(POWER_PATH.replace("ADDR", "VDD").replace("mcu.IO4", "mcu.@I2C_SCL").replace("mcu.IO5", "mcu.@I2C0_SDA"))
    cd = compile_design(p)
    assert cd.ok, [i.message for i in cd.issues]
    p.write_text(POWER_PATH.replace("ADDR", "VDD").replace("mcu.IO4", "mcu.@ADC1_CH9"))
    msg = " ".join(i.message for i in compile_design(p).issues)
    assert "functions on this block:" in msg and "I2C" in msg          # tells the architect what exists


def test_unknown_port_error_points_to_function_and_close_names():
    """An agent writing mcu.SWDIO (a pin function, not a port) is told to use '@SWDIO' and which pin serves it;
    a typo gets the closest port names instead of a truncated list."""
    from hardforge.circuit.compiler import Design
    from hardforge.core import yamlio
    d = yamlio.load(EXAMPLES / "plc_node.design.yaml")
    d["connections"]["T1"] = ["mcu.SWDIO", "dbg.SWDO"]
    msgs = [i.message for i in compile_design(Design(**d)).issues if i.severity == "error"]
    assert any("'mcu.@SWDIO'" in m and "PA13" in m for m in msgs)
    assert any("did you mean SWDIO?" in m for m in msgs)


def test_tvs_clamp_follows_rail_through_fuse_fet_and_shunt():
    """The ideal diode's SMAJ33CA (≈53 V clamp) sits before the fuse/FET; the INA219 shunt feeds the DRV8871
    (45 V): the rail check sees through them, and a local SMAJ24A at VM clears it."""
    from hardforge.circuit.compiler import Design
    from hardforge.core import yamlio
    from hardforge.eda.checks import run_checks
    d = yamlio.load(DATA / "motor_tvs.design.yaml")
    ok = compile_design(Design(**d))
    assert not [f for f in run_checks(ok.board) if f.code == "TVS_CLAMP_OVER_RATING"]
    del d["blocks"]["tvs"]
    bad = [f for f in run_checks(compile_design(Design(**d)).board) if f.code == "TVS_CLAMP_OVER_RATING"]
    assert bad and "45 V" in bad[0].message


def test_can_transceiver_on_mcu_without_can_is_an_error():
    """SN65HVD230 wired to an STM32G031 (no CAN controller) under neutral net names: the transceiver-side check
    catches it; with CAN_TX/CAN_RX names the pin-mux check says the MCU has no CAN at all."""
    from hardforge.circuit.compiler import Design
    from hardforge.core import yamlio
    from hardforge.eda.checks import run_checks
    d = yamlio.load(DATA / "g031_can_bad.design.yaml")
    codes = [f.code for f in run_checks(compile_design(Design(**d)).board)]
    assert codes.count("CAN_PIN_NO_CONTROLLER") == 2
    d["connections"]["CAN_TX"] = d["connections"].pop("TXCAN")
    msgs = [f.message for f in run_checks(compile_design(Design(**d)).board) if f.code == "PIN_MUX"]
    assert any("no CAN peripheral" in m for m in msgs)


def test_charger_feeding_the_load_directly_is_flagged():
    """MCP73831 VBAT on the LDO's input (tracker example) warns about load sharing; behind a TPS2116 mux it
    does not."""
    from hardforge.eda.checks import run_checks
    codes = lambda p: [f.code for f in run_checks(compile_design(p).board)]   # noqa: E731
    assert "CHARGER_LOAD_SHARING" in codes(EXAMPLES / "esp32c3_tracker.design.yaml")
    assert "CHARGER_LOAD_SHARING" not in codes(DATA / "imu_mux.design.yaml")


# parts JLCPCB does not stock (Dec 2026): their BOM lines go out without an LCSC number, on purpose
NOT_STOCKED = {"3034", "RFM95W-868S2", "RFM95W-915S2", "STM32G431CBU6", "MDBT50Q-1MV2", "MAX31865AAP+", "AP63203WU-7"}


def test_every_block_has_its_lcsc_numbers():
    """A new block (or a changed MPN) must bring its row in library/lcsc.csv."""
    from hardforge.agent.blockcheck import harness
    from hardforge.circuit.compiler import Compiler, Design
    from hardforge.circuit.library import default_library
    from hardforge.fab import export
    lcsc, lib, missing = export.load_lcsc(export.LIBRARY_LCSC), default_library(), set()
    for b in lib.blocks.values():
        for c in Compiler(lib).compile(Design(**harness(b))).board.components.values():
            fp = c.footprint.split(":")[-1]
            value = (c.fields or {}).get("MPN") or c.value
            if not fp.startswith(("MountingHole", "SolderJumper")) and not export._lookup(lcsc, value, fp):
                missing.add(value)
    assert missing <= NOT_STOCKED
