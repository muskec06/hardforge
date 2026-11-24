"""Board -> KiCad netlist (kicadxml). Pcbnew can import it directly
(File > Import > Netlist) to start a PCB from an AI-generated design."""
from __future__ import annotations

import uuid
from xml.sax.saxutils import quoteattr, escape

from hardforge.core.model import Board

_NS = uuid.UUID("6b1f0b1e-1d55-4a8e-9a57-6f0d3c1e2a10")


def to_kicad_xml(board: Board, tool: str = "HardForge") -> str:
    o = ['<?xml version="1.0" encoding="utf-8"?>', '<export version="E">', "  <design>",
         f"    <source>{escape(board.name)}.kicad_sch</source>", f"    <tool>{escape(tool)}</tool>",
         "  </design>", "  <components>"]
    for ref in sorted(board.components, key=_ref_key):
        c = board.components[ref]
        uid = str(uuid.uuid5(_NS, f"{board.name}/{ref}"))
        sym = c.fields.get("Symbol", f"hardforge:{c.lib_part or c.value}")
        lib, _, part = sym.partition(":")
        o.append(f"    <comp ref={quoteattr(ref)}>")
        o.append(f"      <value>{escape(c.value)}</value>")
        if c.footprint:
            o.append(f"      <footprint>{escape(c.footprint)}</footprint>")
        extra = {k: v for k, v in c.fields.items() if k != "Symbol"}
        if extra:
            o.append("      <fields>")
            o += [f"        <field name={quoteattr(k)}>{escape(v)}</field>" for k, v in extra.items()]
            o.append("      </fields>")
        o.append(f"      <libsource lib={quoteattr(lib)} part={quoteattr(part)} description={quoteattr(c.description)}/>")
        o.append('      <sheetpath names="/" tstamps="/"/>')
        o.append(f"      <tstamps>{uid}</tstamps>")
        o.append("    </comp>")
    o += ["  </components>", "  <nets>"]
    for i, name in enumerate(sorted(board.nets), 1):
        o.append(f'    <net code="{i}" name={quoteattr(name)} class="Default">')
        for n in sorted(board.nets[name].nodes, key=lambda n: (_ref_key(n.ref), n.pin)):
            fa = f" pinfunction={quoteattr(n.function)}" if n.function else ""
            o.append(f"      <node ref={quoteattr(n.ref)} pin={quoteattr(n.pin)}{fa} pintype={quoteattr(n.type.value)}/>")
        o.append("    </net>")
    o += ["  </nets>", "</export>", ""]
    return "\n".join(o)


def _ref_key(ref: str):
    pre = "".join(c for c in ref if c.isalpha())
    num = "".join(c for c in ref if c.isdigit())
    return (pre, int(num) if num else 0)
