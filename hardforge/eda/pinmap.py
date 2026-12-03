"""Derive the MCU pin map from the netlist and generate a firmware header.
The header is the single contract between hardware and firmware: if the
schematic changes, the header is regenerated and firmware rebuilt/re-tested."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Optional

from hardforge.core.model import Board, Component
from hardforge.eda.mcu_db import McuInfo, find_mcu
from hardforge.eda.parts import find_part


@dataclass
class PinAssignment:
    pin_number: str
    pin_name: str
    net: str
    symbol: str          # C identifier, e.g. RELAY_CTRL
    role: str            # gpio_out | gpio_in | i2c_scl | i2c_sda | uart_tx | uart_rx | spi_* | power | ground | debug | nc
    peripheral: str = ""  # e.g. I2C1, USART2
    valid: bool = True
    problem: str = ""


@dataclass
class BusDevice:
    ref: str
    part: str
    bus: str             # I2C1
    address: Optional[int] = None
    model: str = ""


@dataclass
class PinMap:
    mcu_ref: str
    mcu_value: str
    family: str
    pins: list[PinAssignment] = field(default_factory=list)
    devices: list[BusDevice] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    def by_symbol(self, sym: str) -> Optional[PinAssignment]:
        return next((p for p in self.pins if p.symbol == sym), None)

    @property
    def problems(self) -> list[PinAssignment]:
        return [p for p in self.pins if not p.valid]


def c_ident(name: str) -> str:
    s = name.rsplit("/", 1)[-1]
    s = re.sub(r"[^0-9A-Za-z_]", "_", s).strip("_").upper()
    return ("N_" + s) if s[:1].isdigit() else (s or "UNNAMED")


_ROLE_PATTERNS = [
    (r"(^|_)SCL$|I2C\d?_SCL", "i2c_scl", "I2C", "_SCL"),
    (r"(^|_)SDA$|I2C\d?_SDA", "i2c_sda", "I2C", "_SDA"),
    (r"^QSPI_|_QSPI_", "qspi", "", ""),                       # dedicated flash pins (RP2040 QSPI_*)
    (r"SWDIO|SWCLK|SWD_?IO|SWD_?CLK|(^|_)SWD$|SWO$|NRST|BOOT0", "debug", "", ""),
    (r"(^|_)(FD)?CAN\d?_TXD?$", "can_tx", "CAN", "_TX"),       # CAN 2.0 (bxCAN) or FDCAN peripherals
    (r"(^|_)(FD)?CAN\d?_RXD?$", "can_rx", "CAN", "_RX"),
    (r"(^|_)TXD?$|_TX(_|$)|UART\d?_TX", "uart_tx", "USART", "_TX"),
    (r"(^|_)RXD?$|_RX(_|$)|UART\d?_RX", "uart_rx", "USART", "_RX"),
    (r"SCK$|SCLK$", "spi_sck", "SPI", "_SCK"),
    (r"MOSI$", "spi_mosi", "SPI", "_MOSI"),
    (r"MISO$", "spi_miso", "SPI", "_MISO"),
]


def _serves(func: str, periph: str, suffix: str) -> bool:
    """Does alternate function `func` (e.g. FDCAN1_RX) serve a net needing periph*suffix (CAN*_RX)?"""
    alias = {"CAN": ("CAN", "FDCAN"), "USART": ("USART", "UART", "LPUART")}.get(periph, (periph,))
    return func.startswith(alias) and func.endswith(suffix)


def _infer_direction(board: Board, net) -> str:
    others = [board.components.get(r) for r in net.refs()]
    prefixes = {c.prefix for c in others if c}
    if prefixes & {"SW", "S", "BTN"}:
        return "gpio_in"
    return "gpio_out"


def build_pinmap(board: Board, mcu_ref: Optional[str] = None) -> PinMap:
    mcu_comp: Optional[Component] = board.components.get(mcu_ref) if mcu_ref else None
    if mcu_comp is None:
        mcus = board.mcus()
        if not mcus:
            raise ValueError("no known MCU found in netlist (see hardforge/eda/mcu_db.py)")
        mcu_comp = mcus[0]
    info: McuInfo = find_mcu(mcu_comp)  # type: ignore[assignment]
    pm = PinMap(mcu_ref=mcu_comp.ref, mcu_value=mcu_comp.value, family=info.family)

    bus_of_net: dict[str, str] = {}
    for node, net in sorted(board.pins_of(mcu_comp.ref), key=lambda x: _pin_sort(x[0].pin)):
        fn = node.function or node.pin
        a = PinAssignment(pin_number=node.pin, pin_name=fn, net=net.name, symbol=c_ident(net.name), role="gpio_out")
        if fn.upper().startswith(tuple(p.upper() for p in info.power_pins)) or net.is_power and fn.upper().startswith("V"):
            a.role = "power"
        elif fn.upper().startswith(tuple(g.upper() for g in info.ground_pins)) or net.is_ground:
            a.role = "ground"
        else:
            short = net.short.upper()
            matched = False
            for pat, role, periph, suffix in _ROLE_PATTERNS:
                if re.search(pat, short):
                    matched = True
                    a.role = role
                    if periph:
                        funcs = [f for f in info.functions(fn) if _serves(f, periph, suffix)]
                        if funcs:
                            a.peripheral = funcs[0].rsplit("_", 1)[0]
                            bus_of_net[net.name] = a.peripheral
                        elif info.gpio_matrix and "GPIO" in info.functions(fn):
                            a.peripheral = f"{periph}(matrix)"     # routed through the GPIO matrix
                            bus_of_net[net.name] = a.peripheral
                        elif info.alt:
                            a.valid = False
                            capable = [p for p, fs in info.alt.items()
                                       if any(_serves(f, periph, suffix) for f in fs)]
                            a.problem = (f"net {net.short} needs {periph}*{suffix} but {fn} has "
                                         f"{info.functions(fn) or 'no alternate functions'}; "
                                         + (f"capable pins: {', '.join(capable[:8])}" if capable
                                            else f"this MCU has no {periph} peripheral: choose another MCU"))
                    break
            if not matched:
                a.role = _infer_direction(board, net)
                crystal = any((c := board.components.get(r)) and c.prefix == "Y" for r in net.refs())
                if info.alt and fn in info.alt and "GPIO" not in info.alt[fn] and not (
                        crystal and any(f.startswith("OSC") for f in info.alt[fn])) and not (
                        any(f.startswith("USB_D") for f in info.alt[fn])):      # dedicated USB pins (nRF52840 D+/D-)
                    a.valid, a.problem = False, f"{fn} is not GPIO-capable"
        if len(net.nodes) == 1:
            a.role = "nc"
        pm.pins.append(a)

    # peripheral devices hanging on MCU buses
    for comp in board.components.values():
        part = find_part(comp)
        if not part or part.kind != "i2c":
            continue
        bus = ""
        on = sorted(net.name for _, net in board.pins_of(comp.ref) if net.name in bus_of_net)
        if on:
            bus = bus_of_net[on[0]]
            if bus.endswith("(matrix)"):
                # no fixed instance: a bus is the set of lines it shares (named after its first net)
                bus = f"{bus[:-1]}:{board.nets[on[0]].short})" if on[0] in board.nets else bus
        addr = part.address(board, comp) if part.address else None
        pm.devices.append(BusDevice(ref=comp.ref, part=part.key, bus=bus, address=addr, model=part.device_model))
    return pm


def _pin_sort(p: str):
    m = re.match(r"(\D*)(\d+)", p)
    return (m.group(1), int(m.group(2))) if m else (p, 0)


def _bus_index(periph: str) -> str:
    """'I2C1' -> '1', 'USART2' -> '2' (trailing instance number, not every digit)."""
    m = re.search(r"(\d+)$", periph or "")
    return m.group(1) if m else "0"


def render_header(pm: PinMap, source: str = "") -> str:
    L = [
        "/* AUTO-GENERATED by HardForge from " + (source or "netlist") + " — do not edit by hand.",
        " * Regenerate with: hardforge pinmap <project>                                       */",
        "#ifndef BOARD_PINS_H", "#define BOARD_PINS_H", "", '#include "hf_hal.h"', "",
        f'#define BOARD_MCU_REF   "{pm.mcu_ref}"', f'#define BOARD_MCU_VALUE "{pm.mcu_value}"',
        f'#define BOARD_MCU_FAMILY "{pm.family}"', "",
        "/* ---- GPIO ---- */",
    ]
    for p in pm.pins:
        if p.role in ("gpio_out", "gpio_in"):
            port = p.pin_name[1] if re.match(r"^P[A-K]\d+", p.pin_name) else "0"
            num = re.sub(r"\D", "", p.pin_name.split(".")[-1]) or "0"
            d = "HF_OUTPUT" if p.role == "gpio_out" else "HF_INPUT"
            L.append(f'static const hf_pin_t PIN_{p.symbol} = {{ "{p.symbol}", \'{port}\', {int(num)}, {d} }};'
                     f"  /* {p.pin_name} pin {p.pin_number} */")
    L += ["", "/* ---- Buses ---- */"]
    seen = set()
    for p in pm.pins:
        if p.peripheral and p.peripheral not in seen:
            seen.add(p.peripheral)
            idx = _bus_index(p.peripheral)
            kind = "I2C" if p.peripheral.startswith("I2C") else ("UART" if "USART" in p.peripheral else "SPI")
            L.append(f"#define BOARD_{p.peripheral} {idx}  /* {kind} */")
    L += ["", "/* ---- Bus devices ---- */"]
    for d in pm.devices:
        base = f"DEV_{d.ref}_{d.part.upper()}"
        L.append(f"#define {base}_BUS  {_bus_index(d.bus)}  /* {d.bus or 'unconnected'} */")
        if d.address is not None:
            L.append(f"#define {base}_ADDR 0x{d.address:02X}")
    L += ["", "#endif /* BOARD_PINS_H */", ""]
    return "\n".join(L)
