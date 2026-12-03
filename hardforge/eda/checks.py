"""Design-rule checks on the netlist that KiCad's ERC does not cover:
I2C pull-ups, decoupling, flyback diodes, bus address conflicts, pin-mux
validity, part voltage ratings. Findings are structured so the agent can
reason about and fix them."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Optional

from hardforge.calc.units import parse_value
from hardforge.core.model import Board, PinType
from hardforge.eda.mcu_db import find_mcu
from hardforge.eda.parts import find_part
from hardforge.eda.pinmap import PinMap, build_pinmap


@dataclass
class Finding:
    severity: str        # error | warning | info
    code: str
    message: str
    refs: list[str] = field(default_factory=list)
    suggestion: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def _voltage_of(net_name: str) -> Optional[float]:
    """'+3V3' -> 3.3, '+5V' -> 5.0, '1.8V' -> 1.8, 'VCC' -> None."""
    s = net_name.rsplit("/", 1)[-1].upper().lstrip("+")
    m = re.fullmatch(r"(\d+)V(\d+)", s)
    if m:
        return float(f"{m.group(1)}.{m.group(2)}")
    m = re.fullmatch(r"(\d+(?:\.\d+)?)V", s)
    return float(m.group(1)) if m else None


def run_checks(board: Board, mcu_ref: Optional[str] = None, pinmap: Optional[PinMap] = None) -> list[Finding]:
    F: list[Finding] = []
    gnd = next((n for n in board.nets.values() if n.is_ground), None)

    # 1. single-node nets (floating)
    for net in board.nets.values():
        if len(net.nodes) == 1 and not net.name.lower().startswith("unconnected"):
            node = net.nodes[0]
            if node.type not in (PinType.NO_CONNECT,):
                F.append(Finding("warning", "NET_SINGLE_NODE",
                                 f"net {net.short} has only one connection ({node.key})", [node.ref],
                                 "connect it, or mark the pin no-connect"))

    # 2. MCU power / decoupling
    for mcu in board.mcus():
        info = find_mcu(mcu)
        assert info
        for node, net in board.pins_of(mcu.ref):
            fn = (node.function or "").upper()
            if any(fn.startswith(p.upper()) for p in info.power_pins) and len(net.nodes) == 1:
                F.append(Finding("error", "MCU_POWER_UNCONNECTED", f"{mcu.ref} {fn} not connected", [mcu.ref]))
        vdd_nets: dict[str, int] = {}
        for node, net in board.pins_of(mcu.ref):
            fn = (node.function or "").upper()
            if fn.startswith("VDD") or fn.startswith("VDDA"):
                vdd_nets[net.name] = vdd_nets.get(net.name, 0) + 1
        if gnd:
            for net_name, count in vdd_nets.items():
                caps = board.two_terminal_between(board.nets[net_name], gnd, "C")
                if len(caps) < count:
                    F.append(Finding("warning", "DECOUPLING_LOW",
                                     f"{mcu.ref}: {count} supply pins on {board.nets[net_name].short} "
                                     f"but only {len(caps)} capacitor(s) to GND ({', '.join(caps) or 'none'})",
                                     [mcu.ref, *caps], "place one 100 nF per VDD pin close to the pin, plus bulk 4.7–10 µF"))

    # 3. I2C pull-ups
    for net in board.nets.values():
        s = net.short.upper()
        if re.search(r"(^|_)(SCL|SDA)$", s):
            pullups = [r for r in net.refs()
                       if board.components.get(r) and board.components[r].prefix == "R"
                       and any(n.is_power for n in _other_nets(board, r, net))]
            # TXS0102/TXS0104 level shifters carry 10 kΩ pull-ups on every I/O (TI datasheet, I2C-capable)
            shifter = [r for r in net.refs() if board.components.get(r)
                       and re.search(r"TXS010[24]", f"{board.components[r].value} {getattr(board.components[r], 'lib_id', '')}")]
            if not pullups and not shifter:
                F.append(Finding("error", "I2C_NO_PULLUP", f"I2C line {net.short} has no pull-up resistor",
                                 sorted(net.refs()), "add 2.2k–4.7k to the I/O supply"))

    # 4. inductive loads need flyback diodes
    for k in board.by_prefix("K", "L_RELAY"):
        coil = [net for _, net in board.pins_of(k.ref)]
        diodes = set()
        for i, a in enumerate(coil):
            for b in coil[i + 1:]:
                diodes.update(board.two_terminal_between(a, b, "D"))
        if not diodes:
            F.append(Finding("error", "NO_FLYBACK_DIODE", f"relay {k.ref} coil has no flyback diode",
                             [k.ref], "add 1N4148/1N4007 reverse-biased across the coil"))

    # 5. pin mux + bus address conflicts
    try:
        pm = pinmap or build_pinmap(board, mcu_ref)
    except ValueError as e:
        F.append(Finding("error", "NO_MCU", str(e)))
        pm = None
    if pm:
        for p in pm.problems:
            F.append(Finding("error", "PIN_MUX", p.problem, [pm.mcu_ref], "move the net to a capable pin"))
        seen: dict[tuple[str, int], str] = {}
        for d in pm.devices:
            if d.address is None:
                continue
            k = (d.bus, d.address)
            if k in seen:
                F.append(Finding("error", "I2C_ADDR_CONFLICT",
                                 f"{d.ref} and {seen[k]} both at 0x{d.address:02X} on {d.bus}", [d.ref, seen[k]],
                                 "change an address strap"))
            seen[k] = d.ref
            if not d.bus:
                F.append(Finding("warning", "I2C_DEVICE_ORPHAN", f"{d.ref} ({d.part}) not on an MCU I2C bus", [d.ref]))

    # 6. supply voltage vs part rating
    for comp in board.components.values():
        part = find_part(comp)
        if not part or part.vdd_range == (0.0, 0.0):
            continue
        for node, net in board.pins_of(comp.ref):
            if node.type == PinType.POWER_IN or (node.function or "").upper() in ("V+", "VDD", "VCC"):
                v = _voltage_of(net.name)
                lo, hi = part.vdd_range
                if v is not None and not (lo <= v <= hi):
                    F.append(Finding("error", "SUPPLY_OUT_OF_RANGE",
                                     f"{comp.ref} ({part.key}) supplied from {net.short}={v}V, rated {lo}-{hi}V",
                                     [comp.ref]))

    # 8. a CAN transceiver's TXD/RXD must land on MCU pins with a CAN controller (STM32G031, nRF52840 have none)
    mcu_refs = {m.ref: find_mcu(m) for m in board.mcus()}
    for comp in board.components.values():
        pins = next((v for k, v in CAN_LOGIC_PINS.items() if k in comp.ident()), None)
        if not pins:
            continue
        for node, net in board.pins_of(comp.ref):
            if node.function.upper() not in pins:
                continue
            for n in net.nodes:
                info = mcu_refs.get(n.ref)
                if info is None:
                    continue
                fs = info.alt.get(n.function, [])
                if not any("CAN" in f or "TWAI" in f for f in fs) and not any(
                        f.code == "PIN_MUX" and f"net {net.short} " in f.message for f in F):
                    F.append(Finding("error", "CAN_PIN_NO_CONTROLLER",
                                     f"{comp.ref} {node.function} goes to {n.ref} {n.function}, which has no CAN "
                                     "controller", [comp.ref, n.ref],
                                     "use '@FDCAN1_TX'/'@FDCAN1_RX' on an MCU with CAN (stm32g431k_min, "
                                     "stm32l433_min, ESP32 TWAI)"))

    # 9. a linear Li-ion charger's battery pin feeding the load directly: the load current keeps the charge
    #    current above the termination threshold, so the charger never terminates and the cell floats at 4.2 V
    #    (Microchip AN1149: load sharing). A power mux (TPS2116) between battery and load is the fix.
    for nets in _rails(board):
        refs = {n.ref for net in nets for n in net.nodes}
        chg = [r for r in refs if board.components.get(r) and "MCP73831" in board.components[r].ident()]
        if not chg:
            continue
        bat = {n.ref for net in nets for n in net.nodes if n.ref in chg and n.function.upper() == "V_BAT"}
        if not bat:
            continue
        loads = sorted({n.ref for net in nets for n in net.nodes if n.type == PinType.POWER_IN
                        and n.ref not in chg and "TPS2116" not in board.components[n.ref].ident()})
        if loads:
            F.append(Finding("warning", "CHARGER_LOAD_SHARING",
                             f"{', '.join(sorted(bat))} charges the cell on the rail that also feeds "
                             f"{', '.join(loads)}: with a load the charger may never terminate",
                             [*sorted(bat), *loads],
                             "fine for a duty-cycled load well below the charge current; otherwise put "
                             "power_mux_tps2116 (USB priority, battery fallback) between battery and load"))

    # 7. a TVS's clamp voltage must stay inside the rating of the regulators/switches on the same rail — the rail
    #    continues through fuses, ferrites, shunts and series pass elements (ideal-diode FET, Schottky)
    for nets in _rails(board):
        clamps = [(c, v) for net in nets for r in net.refs() for c in [board.components.get(r)] if c
                  for v in [_rating(c, TVS_CLAMP_V)] if v]
        if not clamps:
            continue
        # the series elements drop little: the lowest clamp on the rail limits it everywhere (a local tvs_local
        # behind the input TVS protects the whole rail)
        tvs, clamp = min(clamps, key=lambda x: x[1])
        for ref in sorted({n.ref for net in nets for n in net.nodes if n.type == PinType.POWER_IN}):
            c = board.components.get(ref)
            vmax = _rating(c, VIN_MAX_V) if c else None
            if vmax and clamp > vmax:
                F.append(Finding("error", "TVS_CLAMP_OVER_RATING",
                                 f"{tvs.ref} clamps {next(n for n in nets if tvs.ref in n.refs()).short} at ≈{clamp:g} V but {c.ref} is rated {vmax:g} V",
                                 [tvs.ref, c.ref], "use a part rated above the clamp (buck_lm5164: 100 V), "
                                 "a lower TVS, or a second lower TVS (tvs_local) at that part"))
    return F


# worst-case clamp voltage at the rated pulse current (datasheets) and the input rating of parts behind a TVS
TVS_CLAMP_V = {"SMAJ24A": 38.9, "SMAJ33A": 53.3, "SMAJ33CA": 53.3, "SMAJ58A": 93.6}
VIN_MAX_V = {"LMR36510": 65, "LM5164": 100, "LM74700": 65, "TPS26600": 62, "AP6320": 32, "AMS1117": 15,
             "DRV8871": 45}
# logic-side pins of CAN transceivers (SN65HVD230: D/R)
CAN_LOGIC_PINS = {"SN65HVD230": ("D", "R"), "TCAN332": ("TXD", "RXD")}
# series elements a supply rail runs through: a surge clamped before them reaches the parts after them
PASS_THROUGH = ("FUSE", "FERRITE", "DMN6140L", "NTMFS016N06", "AO3401A", "SS110")


def _is_shunt(comp) -> bool:
    """A sense resistor below 1 Ω (INA219 shunt): the rail runs straight through it."""
    if not comp.ref.startswith("R"):
        return False
    try:
        return parse_value(comp.value) < 1.0
    except (ValueError, TypeError):
        return False


def _rails(board: Board) -> list[list]:
    """Non-ground nets grouped into rails joined by PASS_THROUGH parts (their pins other than a FET gate)."""
    nets = [n for n in board.nets.values() if not n.is_ground]
    parent = {n.name: n.name for n in nets}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for comp in board.components.values():
        ident = comp.ident()
        if not (any(k in ident for k in PASS_THROUGH) or _is_shunt(comp)):
            continue
        names = [net.name for node, net in board.pins_of(comp.ref)
                 if net.name in parent and node.function.upper() not in ("G", "GATE")]
        for x in names[1:]:
            parent[find(x)] = find(names[0])
    groups: dict[str, list] = {}
    for n in nets:
        groups.setdefault(find(n.name), []).append(n)
    return list(groups.values())


def _rating(comp, table: dict[str, float]) -> Optional[float]:
    ident = comp.ident()
    hit = max((k for k in table if k in ident), key=len, default=None)
    return table[hit] if hit else None


def _other_nets(board: Board, ref: str, exclude):
    return [net for _, net in board.pins_of(ref) if net.name != exclude.name]


def summarize(findings: list[Finding]) -> dict:
    out = {"error": 0, "warning": 0, "info": 0}
    for f in findings:
        out[f.severity] = out.get(f.severity, 0) + 1
    return out
