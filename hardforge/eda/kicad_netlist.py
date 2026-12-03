"""Import KiCad netlists (XML `kicadxml` and S-expression `kicadsexpr`
formats, as produced by `kicad-cli sch export netlist`) into a Board."""
from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from hardforge.core.model import Board, Component, Net, PinRef, PinType
from hardforge.eda import sexpr as S



def _function(fn: str | None, pin: str | None) -> str:
    """Pin name: KiCad 10 netlists write '<name>_<number>' ('PA2_9', 'K_1'); KiCad 9 wrote the bare name."""
    fn = fn or ""
    return fn[: -len(pin) - 1] if pin and fn.endswith("_" + pin) and len(fn) > len(pin) + 1 else fn

def load_netlist(path: Path | str) -> Board:
    path = Path(path)
    text = path.read_text(encoding="utf-8")
    board = _parse_xml(text) if text.lstrip().startswith("<") else _parse_sexpr(text)
    board.source = str(path)
    board.name = path.stem
    return board


def _parse_xml(text: str) -> Board:
    root = ET.fromstring(text)
    b = Board()
    for comp in root.iterfind("./components/comp"):
        ref = comp.get("ref", "")
        fields = {f.get("name", ""): (f.text or "") for f in comp.iterfind("./fields/field")}
        for prop in comp.iterfind("./property"):
            fields.setdefault(prop.get("name", ""), prop.get("value", ""))
        lib = comp.find("libsource")
        b.components[ref] = Component(
            ref=ref,
            value=(comp.findtext("value") or ""),
            footprint=(comp.findtext("footprint") or ""),
            lib_part=lib.get("part", "") if lib is not None else "",
            description=lib.get("description", "") if lib is not None else "",
            fields={k: v for k, v in fields.items() if k},
        )
    for net in root.iterfind("./nets/net"):
        n = Net(name=net.get("name", f"net{net.get('code')}"))
        for node in net.iterfind("node"):
            n.nodes.append(PinRef(ref=node.get("ref", ""), pin=node.get("pin", ""),
                                  function=_function(node.get("pinfunction", ""), node.get("pin", "")),
                                  type=PinType.parse(node.get("pintype"))))
        b.nets[n.name] = n
    return b


def _parse_sexpr(text: str) -> Board:
    root = S.parse(text)
    b = Board()
    comps = S.child(root, "components") or []
    for comp in S.children(comps, "comp"):
        ref = S.value(comp, "ref")
        fields = {}
        for f in S.children(S.child(comp, "fields") or [], "field"):
            name = S.value(f, "name")
            vals = [x for x in f[1:] if not isinstance(x, list)]
            fields[name] = str(vals[0]) if vals else ""
        for p in S.children(comp, "property"):
            fields.setdefault(S.value(p, "name"), S.value(p, "value"))
        lib = S.child(comp, "libsource")
        b.components[ref] = Component(
            ref=ref, value=S.value(comp, "value"), footprint=S.value(comp, "footprint"),
            lib_part=S.value(lib, "part") if lib else "",
            description=S.value(lib, "description") if lib else "",
            fields={k: v for k, v in fields.items() if k})
    for net in S.children(S.child(root, "nets") or [], "net"):
        n = Net(name=S.value(net, "name") or f"net{S.value(net, 'code')}")
        for node in S.children(net, "node"):
            n.nodes.append(PinRef(ref=S.value(node, "ref"), pin=S.value(node, "pin"),
                                  function=_function(S.value(node, "pinfunction"), S.value(node, "pin")),
                                  type=PinType.parse(S.value(node, "pintype"))))
        b.nets[n.name] = n
    return b
