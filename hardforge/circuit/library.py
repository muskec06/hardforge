"""Part catalog + block library loading. Blocks are verified, parametric
sub-circuits; the AI composes blocks instead of drawing raw schematics."""
from __future__ import annotations

import re

from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

from hardforge.core import yamlio
from pydantic import BaseModel, Field, field_validator

from hardforge.core.model import PinType

LIB_DIR = Path(__file__).resolve().parents[1] / "library"


class PinDef(BaseModel):
    number: str
    name: str
    type: PinType = PinType.PASSIVE


class PartDef(BaseModel):
    key: str
    symbol: str                       # KiCad lib_id "Lib:Name"
    footprint: str
    prefix: str
    mpn: str = ""
    height_mm: Optional[float] = None  # seated height; else the package maximum (place/height.py)
    lcsc: str = ""                    # JLCPCB/LCSC part number (C…) for fixed parts; passives via the design's map
    description: str = ""
    pins_source: str = ""             # where the pin names come from when the official symbol leaves them unnamed
    pins: list[PinDef]

    @field_validator("pins", mode="before")
    @classmethod
    def _pins(cls, v):
        out = []
        for p in v:
            if isinstance(p, str):
                parts = p.split()
                out.append({"number": parts[0], "name": parts[1],
                            "type": PinType.parse(parts[2] if len(parts) > 2 else "passive")})
            else:
                out.append(p)
        return out

    def pin(self, ident: str) -> Optional[PinDef]:
        """Resolve by pin name first, then by number."""
        for p in self.pins:
            if p.name == ident:
                return p
        for p in self.pins:
            if p.number == ident:
                return p
        return None

    @property
    def lib(self) -> str:
        return self.symbol.split(":", 1)[0]

    @property
    def lib_part(self) -> str:
        return self.symbol.split(":", 1)[-1]


class ParamDef(BaseModel):
    default: Any = None
    choices: Optional[list[Any]] = None
    type: str = "str"
    doc: str = ""


class PortDef(BaseModel):
    type: str = "signal"              # signal | power_in | power_out | ground | passive
    optional: bool = False
    if_unbound: str = "warn"          # warn | no_connect  (no_connect => KiCad NC flag, no finding)


class PartUse(BaseModel):
    part: str
    value: Optional[str] = None
    when: Optional[str] = None
    footprint: Optional[str] = None


class CalcUse(BaseModel):
    fn: str
    args: dict[str, Any] = Field(default_factory=dict)
    set: dict[str, str] = Field(default_factory=dict)     # param <- result key (when param == "auto")
    doc: str = ""


class BlockDef(BaseModel):
    name: str
    title: str = ""
    description: str = ""
    params: dict[str, ParamDef] = Field(default_factory=dict)
    ports: dict[str, PortDef] = Field(default_factory=dict)
    expose: Optional[str] = None
    keep_exposed: list[str] = Field(default_factory=list)
    parts: dict[str, PartUse] = Field(default_factory=dict)
    nets: dict[str, list[str]] = Field(default_factory=dict)
    placement: list[dict[str, Any]] = Field(default_factory=list)
    calc: list[CalcUse] = Field(default_factory=list)
    currents: dict[str, Any] = Field(default_factory=dict)   # block net/port → worst-case current (A)

    @field_validator("ports", mode="before")
    @classmethod
    def _shorthand(cls, v):
        if not v:
            return {}
        return {k: ({"type": x} if isinstance(x, str) else (x or {})) for k, x in v.items()}

    @field_validator("params", mode="before")
    @classmethod
    def _param_shorthand(cls, v):
        """`freq: 8MHz` is a parameter whose default is 8MHz (a mapping is the full ParamDef)."""
        if not v:
            return {}
        return {k: (x if isinstance(x, dict) else {"default": x}) for k, x in v.items()}

    def catalog_line(self) -> str:
        """One line for the architect's library list: name, title, the description's first sentence, ports
        ('?' = optional), param names. The full block (all guidance, defaults, choices) is in hf_block_info."""
        d = re.sub(r"\s+", " ", self.description.strip())
        first = re.split(r"(?<=[.!?])\s", d, maxsplit=1)[0]
        if len(first) > 180:
            first = first[:177] + "…"
        ports = " ".join(k + ("?" if p.optional else "") for k, p in self.ports.items())
        return (f"{self.name} — {self.title}. {first} | ports: {ports}"
                + (f" | params: {' '.join(self.params)}" if self.params else "")
                + (f" | MCU pins of {self.expose}" if self.expose else ""))

    def summary(self) -> dict:
        """Compact description for the AI architect's context."""
        return {
            "name": self.name, "title": self.title, "description": self.description.strip(),
            "params": {k: {"default": p.default, **({"choices": p.choices} if p.choices else {})}
                       for k, p in self.params.items()},
            "ports": {k: p.type + (" (optional)" if p.optional else "") for k, p in self.ports.items()},
            "exposes_pins_of": self.expose,
        }


class Library:
    def __init__(self, root: Path = LIB_DIR, extra_dirs: list[Path] | None = None):
        self.parts: dict[str, PartDef] = {}
        self.blocks: dict[str, BlockDef] = {}
        for d in [root, *(extra_dirs or [])]:
            pf = d / "parts.yaml"
            if pf.exists():
                for k, v in (yamlio.load(pf) or {}).items():
                    self.parts[k] = PartDef(key=k, **v)
            for bf in sorted((d / "blocks").glob("*.yaml")):
                b = BlockDef(**yamlio.load(bf))
                self.blocks[b.name] = b

    def part(self, key: str) -> PartDef:
        if key not in self.parts:
            raise KeyError(f"unknown part '{key}' (catalog has {len(self.parts)} parts)")
        return self.parts[key]

    def block(self, name: str) -> BlockDef:
        if name not in self.blocks:
            raise KeyError(f"unknown block '{name}' (available: {', '.join(sorted(self.blocks))})")
        return self.blocks[name]


import threading as _threading
from contextlib import contextmanager as _contextmanager

_local = _threading.local()


@_contextmanager
def using_library(lib: "Library"):
    """Make `default_library()` return `lib` in this thread (draft checks: a block with new parts must be
    visible to every stage that looks parts up, e.g. the placement spec)."""
    prev = getattr(_local, "lib", None)
    _local.lib = lib
    try:
        yield lib
    finally:
        _local.lib = prev


def default_library() -> Library:
    lib = getattr(_local, "lib", None)
    return lib if lib is not None else _default_library()


@lru_cache(maxsize=1)
def _default_library() -> Library:
    """The curated library plus approved extra libraries (HF_LIBRARY_DIRS, os.pathsep-separated; the
    service adds its <root>/library_approved). Later directories override earlier keys."""
    import os
    extra = [Path(p) for p in os.environ.get("HF_LIBRARY_DIRS", "").split(os.pathsep) if p.strip()]
    return Library(extra_dirs=[d for d in extra if d.is_dir()])


default_library.cache_clear = _default_library.cache_clear      # type: ignore[attr-defined]
