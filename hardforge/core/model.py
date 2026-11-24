"""Tool-agnostic board model. Every EDA importer produces a `Board`;
every downstream stage (checks, pin map, SPICE, emulation) consumes it."""
from __future__ import annotations

from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class PinType(str, Enum):
    INPUT = "input"
    OUTPUT = "output"
    BIDIR = "bidirectional"
    POWER_IN = "power_in"
    POWER_OUT = "power_out"
    PASSIVE = "passive"
    OPEN_COLLECTOR = "open_collector"
    NO_CONNECT = "no_connect"
    UNSPECIFIED = "unspecified"

    @classmethod
    def parse(cls, raw: str | None) -> "PinType":
        if not raw:
            return cls.UNSPECIFIED
        raw = raw.lower().replace("+no_connect", "")
        aliases = {"tri_state": "bidirectional", "free": "unspecified",
                   "open_emitter": "open_collector", "power_input": "power_in",
                   "power_output": "power_out", "no_connect": "no_connect"}
        raw = aliases.get(raw, raw)
        try:
            return cls(raw)
        except ValueError:
            return cls.UNSPECIFIED


class PinRef(BaseModel):
    ref: str                     # component reference, e.g. "U1"
    pin: str                     # pin number, e.g. "42"
    function: str = ""           # pin name, e.g. "PB6"
    type: PinType = PinType.UNSPECIFIED

    @property
    def key(self) -> str:
        return f"{self.ref}.{self.pin}"


class Component(BaseModel):
    ref: str
    value: str = ""
    footprint: str = ""
    lib_part: str = ""
    description: str = ""
    fields: dict[str, str] = Field(default_factory=dict)

    @property
    def mpn(self) -> str:
        for k in ("MPN", "Manufacturer_Part_Number", "PartNumber", "LCSC"):
            if self.fields.get(k):
                return self.fields[k]
        return ""

    @property
    def prefix(self) -> str:
        return "".join(c for c in self.ref if c.isalpha()).upper()

    def ident(self) -> str:
        """Best text to match against part libraries."""
        return " ".join(x for x in (self.mpn, self.value, self.lib_part) if x).upper()


class Net(BaseModel):
    name: str
    nodes: list[PinRef] = Field(default_factory=list)

    @property
    def short(self) -> str:
        return self.name.rsplit("/", 1)[-1]

    def refs(self) -> set[str]:
        return {n.ref for n in self.nodes}

    @property
    def is_ground(self) -> bool:
        s = self.short.upper()
        return s in {"GND", "VSS", "0", "AGND", "DGND", "GNDA", "GNDD"} or s.startswith("GND")

    @property
    def is_power(self) -> bool:
        s = self.short.upper().lstrip("+")
        if self.is_ground:
            return False
        return (self.short.startswith("+") or s.startswith(("VCC", "VDD", "VBUS", "VIN", "VBAT"))
                or (s[:1].isdigit() and "V" in s))


class Board(BaseModel):
    name: str = "board"
    source: str = ""
    components: dict[str, Component] = Field(default_factory=dict)
    nets: dict[str, Net] = Field(default_factory=dict)

    # ---- queries -------------------------------------------------------
    def net_of(self, ref: str, pin: str) -> Optional[Net]:
        for net in self.nets.values():
            for n in net.nodes:
                if n.ref == ref and (n.pin == pin or n.function == pin):
                    return net
        return None

    def pins_of(self, ref: str) -> list[tuple[PinRef, Net]]:
        out = []
        for net in self.nets.values():
            for n in net.nodes:
                if n.ref == ref:
                    out.append((n, net))
        return out

    def by_prefix(self, *prefixes: str) -> list[Component]:
        p = {x.upper() for x in prefixes}
        return [c for c in self.components.values() if c.prefix in p]

    def find_net(self, short_name: str) -> Optional[Net]:
        for net in self.nets.values():
            if net.short.upper() == short_name.upper():
                return net
        return None

    def two_terminal_between(self, net_a: Net, net_b: Net, prefix: str) -> list[str]:
        """Refs of 2-pin parts with prefix (R, C, D...) bridging net_a and net_b."""
        a, b = net_a.refs(), net_b.refs()
        return sorted(r for r in a & b if self.components.get(r) and self.components[r].prefix == prefix.upper())

    def mcus(self) -> list[Component]:
        from hardforge.eda.mcu_db import find_mcu
        return [c for c in self.components.values() if find_mcu(c) is not None]
