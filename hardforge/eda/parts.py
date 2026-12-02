"""Peripheral part library: maps schematic parts to bus type, address rules,
electrical limits and the virtual device model used in emulation."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional

from hardforge.core.model import Board, Component


@dataclass
class PartInfo:
    key: str
    match: tuple[str, ...]
    kind: str                         # i2c | spi | uart | gpio_out | gpio_in | relay | led
    device_model: str = ""            # virtual device class name in hardforge.emu.devices
    vdd_range: tuple[float, float] = (0.0, 0.0)
    address: Optional[Callable[[Board, Component], int]] = None
    datasheet: str = ""
    notes: list[str] = field(default_factory=list)


def _tmp102_addr(board: Board, comp: Component) -> int:
    # ADD0 strap: GND=0x48, V+=0x49, SDA=0x4A, SCL=0x4B (TI TMP102 datasheet, Table 4)
    net = board.net_of(comp.ref, "ADD0")
    if net is None:
        return 0x48
    s = net.short.upper()
    if net.is_ground:
        return 0x48
    if "SDA" in s:
        return 0x4A
    if "SCL" in s:
        return 0x4B
    if net.is_power:
        return 0x49
    return 0x48


def _bme280_addr(board: Board, comp: Component) -> int:
    net = board.net_of(comp.ref, "SDO")
    return 0x77 if (net and net.is_power) else 0x76


def _at24_addr(board: Board, comp: Component) -> int:
    addr = 0x50
    for bit, pin in enumerate(("A0", "A1", "A2")):
        net = board.net_of(comp.ref, pin)
        if net and net.is_power:
            addr |= 1 << bit
    return addr


def _strap_high(board: Board, comp: Component, pin: str) -> bool:
    """Address strap tied high: directly to a supply, or through a 0 Ω selection resistor."""
    net = board.net_of(comp.ref, pin)
    if net is None or net.is_ground:
        return False
    if net.is_power:
        return True
    for ref in net.refs() - {comp.ref}:
        r = board.components.get(ref)
        if r and r.prefix == "R" and r.value.strip().upper() in ("0", "0R", "0Ω", "0OHM"):
            if any(other.name != net.name and other.is_power for _, other in board.pins_of(ref)):
                return True
    return False


PARTS: list[PartInfo] = [
    PartInfo("tmp102", ("TMP102",), "i2c", "TMP102", (1.4, 3.6), _tmp102_addr,
             "https://www.ti.com/lit/ds/symlink/tmp102.pdf"),
    PartInfo("bme280", ("BME280",), "i2c", "", (1.71, 3.6), _bme280_addr),
    PartInfo("at24c02", ("AT24C02", "24LC02", "AT24C"), "i2c", "AT24C02", (1.7, 5.5), _at24_addr),
    # SA0/ADDR straps (ST LIS3DH §6.1.1, ST LSM6DSO §6.1.1, Sensirion SHT3x-DIS Table 8)
    PartInfo("lis3dh", ("LIS3DH",), "i2c", "LIS3DH", (1.71, 3.6), lambda b, c: 0x19 if _strap_high(b, c, "SDO") else 0x18),
    PartInfo("lsm6dso", ("LSM6DS",), "i2c", "LSM6DSO", (1.71, 3.6),
             lambda b, c: 0x6B if _strap_high(b, c, "SDO/SA0") else 0x6A),
    PartInfo("sht31", ("SHT31", "SHT30", "SHT35"), "i2c", "SHT31", (2.15, 5.5),
             lambda b, c: 0x45 if _strap_high(b, c, "ADDR") else 0x44),
    PartInfo("relay", ("RELAY", "G5V", "SRD-", "HF46F"), "relay", "Relay"),
    PartInfo("led", ("LED",), "led", "Led"),
]


def find_part(comp: Component) -> Optional[PartInfo]:
    ident = comp.ident()
    for p in PARTS:
        if any(m in ident for m in p.match):
            return p
    if comp.prefix == "K":
        return next(p for p in PARTS if p.key == "relay")
    return None
