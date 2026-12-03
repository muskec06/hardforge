"""Design IR -> Board compiler.

A Design is what the AI architect (or a human) writes: block instances with
parameters, port bindings and named connections. Compilation is fully
deterministic; every problem is reported as a structured `CompileIssue` with
a path, so an LLM can repair it.
"""
from __future__ import annotations

import re
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional

from hardforge.core import yamlio
from pydantic import BaseModel, Field, model_validator

from hardforge.circuit.library import BlockDef, Library, PartDef, default_library
from hardforge.calc.units import parse_value
from hardforge.core.model import Board, Component, Net, PinRef, PinType
from hardforge.eda.mcu_db import find_mcu


# ------------------------------------------------------------------ IR
class Instance(BaseModel):
    block: str
    params: dict[str, Any] = Field(default_factory=dict)
    ports: dict[str, str] = Field(default_factory=dict)     # port -> global net


_UNIT_RE = re.compile(r"^\s*[\d.]+\s*[pnuµmkMG]?(Hz|F)\s*$")


def _unit_of(value: Any) -> Optional[str]:
    """'Hz' or 'F' when a value is written with that unit ("8MHz", "20pF"); None otherwise. Frequencies and
    capacitances must carry their unit: a bare 8 would be an 8 Hz crystal, '8m' is 8 milli-something."""
    m = _UNIT_RE.match(str(value))
    return m.group(1) if m else None


class BoardIntent(BaseModel):
    """M2.3 design intent for the board (all optional; the engine/profile fills the rest)."""
    size: Optional[list[float]] = None                 # [width, height] mm
    layers: int = 2
    sides: int = 1                                      # 1 = components on top only
    fab: str = "jlcpcb_2layer"
    edges: dict[str, str] = Field(default_factory=dict)  # "usb" or "usb.J" -> top|right|bottom|left

    @model_validator(mode="after")
    def _fab_for_layers(self):
        """`layers: 4` with a 2-layer profile picks the same fab's 4-layer one (jlcpcb_2layer → jlcpcb_4layer)."""
        if self.layers == 4 and self.fab.endswith("_2layer"):
            four = self.fab[:-len("_2layer")] + "_4layer"
            if (Path(__file__).resolve().parent.parent / "library" / "fab" / f"{four}.yaml").exists():
                self.fab = four
        return self


class Design(BaseModel):
    name: str
    description: str = ""
    board: BoardIntent = Field(default_factory=BoardIntent)
    blocks: dict[str, Instance]
    connections: dict[str, list[str]] = Field(default_factory=dict)  # net -> ["inst.PORT" | "inst.@FUNC"]

    @classmethod
    def load(cls, path: Path | str) -> "Design":
        return cls(**yamlio.load(path))


@dataclass
class CompileIssue:
    severity: str          # error | warning
    path: str              # e.g. "blocks.temp.params.addr_strap"
    message: str


@dataclass
class PartInstance:
    ref: str
    instance: str          # block instance id
    key: str               # local key inside the block
    part: str              # catalog key
    symbol: str
    footprint: str
    value: str
    uuid: str


@dataclass
class PlacementHint:
    rule: str
    instance: str
    data: dict[str, Any]


@dataclass
class CompiledDesign:
    design: Design
    board: Board
    parts: dict[str, PartInstance] = field(default_factory=dict)
    hints: list[PlacementHint] = field(default_factory=list)
    issues: list[CompileIssue] = field(default_factory=list)
    pin_assignments: dict[str, str] = field(default_factory=dict)   # "mcu.@I2C1_SCL" -> "PB6"
    no_connects: list[str] = field(default_factory=list)            # "U3.3" pins to flag as NC
    calcs: dict[str, list[dict]] = field(default_factory=dict)      # instance -> calculator runs
    net_currents: dict[str, float] = field(default_factory=dict)    # net -> worst-case current (A)

    @property
    def ok(self) -> bool:
        return not any(i.severity == "error" for i in self.issues)

    def refs_of(self, instance: str) -> list[str]:
        return [p.ref for p in self.parts.values() if p.instance == instance]

    def to_dict(self) -> dict:
        return {"ok": self.ok, "issues": [asdict(i) for i in self.issues],
                "parts": {k: asdict(v) for k, v in self.parts.items()},
                "pin_assignments": self.pin_assignments, "calcs": self.calcs,
                "hints": [asdict(h) for h in self.hints]}


class CompileError(Exception):
    def __init__(self, issues: list[CompileIssue]):
        self.issues = issues
        super().__init__("; ".join(f"{i.path}: {i.message}" for i in issues if i.severity == "error"))


# ------------------------------------------------------------------ helpers
_TPL = re.compile(r"\{(\w+)\}")
_NS = uuid.UUID("6b1f0b1e-1d55-4a8e-9a57-6f0d3c1e2a10")


def _render(text: str, params: dict[str, Any]) -> str:
    def sub(m):
        v = params.get(m.group(1), m.group(0))
        if isinstance(v, bool):
            return "true" if v else "false"
        return str(v)
    return _TPL.sub(sub, text)


def _amps(s: str) -> float:
    """A current: a value with units ("500mA") or plain arithmetic on rendered parameters
    ("1*3.3/(6*0.85)"; each number may carry an SI suffix)."""
    if not re.search(r"[*/()]|(?<=[\w.])(?<![eE])[+-]", s):
        return parse_value(s)
    toks = re.split(r"([+\-*/()])", s.replace(" ", ""))
    expr = "".join(x if x in "+-*/()" else repr(parse_value(x)) for x in toks if x)
    if not re.fullmatch(r"[\d.e+\-*/()]+", expr):
        raise ValueError(s)
    return float(eval(expr, {"__builtins__": {}}, {}))   # digits and operators only (checked above)


def _serves_function(info, fs: list[str], func: str) -> bool:
    """Can a pin with alternate functions `fs` take `@func`? Exact name, or on a GPIO-matrix MCU (ESP32,
    nRF52840: any peripheral on any GPIO) the generic peripheral: I2C_SCL / I2C0_SDA → I2C, UART_TX → UART."""
    if func in fs:
        return True
    return bool(getattr(info, "gpio_matrix", False)) and re.sub(r"\d*_.*$", "", func) in fs and "_" in func


def _truthy(s: str) -> bool:
    """`when:` value after rendering; a leading '!' negates it (`when: "!{usb}"`)."""
    s = s.strip()
    if s.startswith("!"):
        return not _truthy(s[1:])
    return s.lower() not in ("", "0", "false", "no", "off", "none")


# ------------------------------------------------------------------ compiler
class Compiler:
    def __init__(self, library: Optional[Library] = None):
        self.lib = library or default_library()

    def compile(self, design: Design, strict: bool = False) -> CompiledDesign:
        issues: list[CompileIssue] = []
        board = Board(name=design.name, source="design")
        out = CompiledDesign(design, board, issues=issues)
        counters: dict[str, int] = {}
        nets: dict[str, list[PinRef]] = {}
        # per instance: port -> list of PinRef (where the port lands inside the block)
        port_pins: dict[str, dict[str, list[PinRef]]] = {}
        pin_current: dict[str, float] = {}                 # "U1.3" -> A (block `currents:`)
        port_internal_net: dict[str, dict[str, str]] = {}
        exposed: dict[str, dict[str, PinRef]] = {}
        mcu_part: dict[str, PartDef] = {}
        failed: set[str] = set()      # instances whose block is unknown: suppress cascading errors

        for inst_id, inst in design.blocks.items():
            path = f"blocks.{inst_id}"
            try:
                blk = self.lib.block(inst.block)
            except KeyError as e:
                issues.append(CompileIssue("error", f"{path}.block", str(e)))
                failed.add(inst_id)
                continue
            params = self._params(blk, inst, path, issues)
            out.calcs[inst_id] = self._calc(blk, params, path, issues)
            local_refs: dict[str, tuple[str, PartDef]] = {}

            # parts
            for key, use in blk.parts.items():
                if use.when is not None and not _truthy(_render(use.when, params)):
                    continue
                pkey = _render(use.part, params)
                try:
                    pdef = self.lib.part(pkey)
                except KeyError as e:
                    issues.append(CompileIssue("error", f"{path}.parts.{key}", str(e)))
                    continue
                counters[pdef.prefix] = counters.get(pdef.prefix, 0) + 1
                ref = f"{pdef.prefix}{counters[pdef.prefix]}"
                value = _render(use.value, params) if use.value else pkey
                uid = str(uuid.uuid5(_NS, f"{design.name}/{inst_id}/{key}"))
                fp = use.footprint or pdef.footprint
                board.components[ref] = Component(
                    ref=ref, value=value, footprint=fp, lib_part=pdef.lib_part, description=pdef.description,
                    fields={k: v for k, v in {"MPN": pdef.mpn, "LCSC": pdef.lcsc, "Symbol": pdef.symbol, "HF_Block": inst_id,
                                              "HF_Key": key}.items() if v})
                out.parts[ref] = PartInstance(ref, inst_id, key, pkey, pdef.symbol, fp, value, uid)
                local_refs[key] = (ref, pdef)
                if blk.expose == key and find_mcu(board.components[ref]) is not None:
                    mcu_part[inst_id] = pdef

            # block-internal nets
            used: set[tuple[str, str]] = set()
            port_pins[inst_id] = {}
            port_internal_net[inst_id] = {}
            for raw_name, endpoints in blk.nets.items():
                nname = _render(raw_name, params)
                pins: list[PinRef] = []
                for ep in endpoints:
                    pins.extend(self._endpoint(ep, local_refs, f"{path}.nets.{nname}", issues, blk))
                exposed_ref = local_refs.get(blk.expose, (None,))[0] if blk.expose else None
                if (nname not in blk.ports and len(pins) == 1 and pins[0].ref == exposed_ref and any(
                        str(ep).split(".", 1)[0] in blk.parts and str(ep).split(".", 1)[0] not in local_refs
                        for ep in endpoints)):
                    continue        # its other parts are disabled by `when` (no crystal): the MCU pin stays a GPIO
                used.update((pr.ref, pr.pin) for pr in pins)
                if nname in blk.ports:
                    port_pins[inst_id].setdefault(nname, []).extend(pins)
                else:
                    gname = f"/{inst_id}/{nname}"
                    nets.setdefault(gname, []).extend(pins)
                    if nname in blk.keep_exposed:
                        port_internal_net[inst_id][nname] = gname

            for raw_name, amps in blk.currents.items():
                nname = _render(raw_name, params)
                try:
                    i_a = _amps(_render(str(amps), params))
                except (ValueError, TypeError):
                    issues.append(CompileIssue("error", f"{path}.currents.{nname}", f"not a current: {amps!r}"))
                    continue
                pins = port_pins[inst_id].get(nname) or nets.get(f"/{inst_id}/{nname}") or []
                if not pins:
                    issues.append(CompileIssue("warning", f"{path}.currents.{nname}", "no such net in the block"))
                for pr in pins:
                    pin_current[pr.key] = max(pin_current.get(pr.key, 0.0), i_a)

            # exposed pins (e.g. MCU GPIOs) become ports
            exposed[inst_id] = {}
            if blk.expose and blk.expose in local_refs:
                ref, pdef = local_refs[blk.expose]
                for p in pdef.pins:
                    if (ref, p.number) not in used:
                        exposed[inst_id][p.name] = PinRef(ref=ref, pin=p.number, function=p.name, type=p.type)

            for pname in blk.ports:
                if pname not in port_pins[inst_id]:
                    port_pins[inst_id][pname] = []
            for k in inst.ports:
                if k not in blk.ports:
                    issues.append(CompileIssue("error", f"{path}.ports.{k}",
                                               f"block '{blk.name}' has no port '{k}' (ports: {', '.join(blk.ports)})"))
            for hint in blk.placement:
                d = {k: (_render(v, params) if isinstance(v, str) else v) for k, v in hint.items()}
                keys = [d.get("part")] + list(d.get("parts") or []) + [str(d.get("to", "")).partition(".")[0]]
                if any(k in blk.parts and k not in local_refs for k in keys if k):
                    continue                   # a part disabled by `when`: its placement rule goes with it
                rule = d.pop("rule", "")
                out.hints.append(PlacementHint(rule, inst_id, self._map_hint(d, local_refs)))

        # ---------------- bind ports and connections to global nets
        bound: dict[tuple[str, str], str] = {}

        def attach(inst_id: str, port: str, net: str, path: str) -> None:
            if inst_id in failed:
                return
            key = (inst_id, port)
            if key in bound and bound[key] != net:
                issues.append(CompileIssue("error", path, f"{inst_id}.{port} bound to both '{bound[key]}' and '{net}'"))
                return
            bound[key] = net
            if port in port_pins.get(inst_id, {}):
                nets.setdefault(net, []).extend(port_pins[inst_id][port])
                if port in port_internal_net.get(inst_id, {}):
                    self._merge(nets, port_internal_net[inst_id][port], net)
            elif port in port_internal_net.get(inst_id, {}):
                self._merge(nets, port_internal_net[inst_id][port], net)
            elif port in exposed.get(inst_id, {}):
                nets.setdefault(net, []).append(exposed[inst_id][port])
            else:
                issues.append(CompileIssue("error", path, self._no_port_msg(inst_id, port, port_pins, exposed, mcu_part)))

        for inst_id, inst in design.blocks.items():
            for port, net in inst.ports.items():
                attach(inst_id, port, net, f"blocks.{inst_id}.ports.{port}")

        # explicit pin names are reserved first so '@FUNC' never steals them
        taken: dict[str, set[str]] = {}
        for endpoints in design.connections.values():
            for ep in endpoints:
                inst_id, _, port = ep.partition(".")
                if port and not port.startswith("@"):
                    taken.setdefault(inst_id, set()).add(port)
        pre = self._match_functions(design, mcu_part, exposed, taken)
        for net, endpoints in design.connections.items():
            for i, ep in enumerate(endpoints):
                path = f"connections.{net}[{i}]"
                if "." not in ep:
                    issues.append(CompileIssue("error", path, f"endpoint '{ep}' must be 'instance.PORT'"))
                    continue
                inst_id, port = ep.split(".", 1)
                if inst_id not in design.blocks:
                    issues.append(CompileIssue("error", path, f"unknown instance '{inst_id}'"))
                    continue
                if inst_id in failed:
                    continue
                if port.startswith("@"):
                    queue = pre.get((inst_id, port[1:])) or [None]
                    pin = queue.pop(0) if queue else None
                    if pin:
                        taken.setdefault(inst_id, set()).add(pin)
                    else:
                        pin = self._resolve_function(inst_id, port[1:], mcu_part, exposed, taken, bound, path, issues)
                    if not pin:
                        continue
                    # the same '@FUNC' on several nets (generic '@I2C' on an ESP32) gets one entry per net
                    out.pin_assignments[ep if ep not in out.pin_assignments else f"{ep} ({net})"] = pin
                    port = pin
                attach(inst_id, port, net, path)

        # a block rule naming one of its ports ('noisy net: OUT1') means the net that port is bound to
        for h in out.hints:
            n = h.data.get("net")
            if isinstance(n, str) and (h.instance, n) in bound:
                h.data["net"] = bound[(h.instance, n)]

        # unbound required ports
        for inst_id, inst in design.blocks.items():
            if inst_id not in port_pins:
                continue
            blk = self.lib.block(inst.block)
            for pname, pdef in blk.ports.items():
                if (inst_id, pname) in bound:
                    continue
                pins = port_pins[inst_id].get(pname, [])
                if pdef.optional:
                    if pdef.if_unbound == "no_connect":
                        for p in pins:
                            p.type = PinType.NO_CONNECT
                            out.no_connects.append(p.key)
                    if pins:
                        nets.setdefault(f"/{inst_id}/{pname}", []).extend(pins)
                else:
                    issues.append(CompileIssue("error", f"blocks.{inst_id}.ports",
                                               f"required port '{pname}' ({pdef.type}) of '{inst_id}' is not connected"))

        for name, pins in nets.items():
            if pins:
                uniq = list({p.key: p for p in pins}.values())
                board.nets[name] = Net(name=name, nodes=uniq)
                amps = max((pin_current.get(p.key, 0.0) for p in uniq), default=0.0)
                if amps > 0:
                    out.net_currents[name] = amps
        if strict and not out.ok:
            raise CompileError(issues)
        return out

    # ---------------------------------------------------------------- pieces
    def _params(self, blk: BlockDef, inst: Instance, path: str, issues: list[CompileIssue]) -> dict[str, Any]:
        params = {k: p.default for k, p in blk.params.items()}
        for k, v in inst.params.items():
            if k not in blk.params:
                issues.append(CompileIssue("error", f"{path}.params.{k}",
                                           f"block '{blk.name}' has no parameter '{k}' (has: {', '.join(blk.params) or 'none'})"))
                continue
            pd = blk.params[k]
            if pd.choices is not None and str(v) not in [str(c) for c in pd.choices]:
                issues.append(CompileIssue("error", f"{path}.params.{k}", f"'{v}' not in {pd.choices}"))
                continue
            unit = _unit_of(pd.default)
            if unit and _unit_of(v) != unit:
                issues.append(CompileIssue("error", f"{path}.params.{k}",
                                           f"'{v}' needs a unit in {unit} like the default '{pd.default}' "
                                           f"(e.g. 8MHz, 20pF)"))
                continue
            params[k] = v
        return params

    @staticmethod
    def _calc(blk: BlockDef, params: dict[str, Any], path: str, issues: list[CompileIssue]) -> list[dict]:
        """Run the block's calculators in order; fill "auto" params; turn warnings into issues."""
        from hardforge import calc
        runs = []
        for i, cu in enumerate(blk.calc):
            cpath = f"{path}.calc[{i}].{cu.fn}"
            targets = [p for p in cu.set if str(params.get(p, "")).lower() == "auto"]
            if cu.set and not targets:
                continue
            args = {k: _render(str(v), params) if isinstance(v, str) else v for k, v in cu.args.items()}
            try:
                res = calc.run(cu.fn, args)
            except (KeyError, ValueError, TypeError) as e:
                issues.append(CompileIssue("error", cpath, f"calculator failed: {e}"))
                continue
            for p in targets:
                params[p] = calc.as_param(cu.set[p], res[cu.set[p]])
            for w in res["warnings"]:
                issues.append(CompileIssue("warning", cpath, w))
            runs.append({"fn": cu.fn, "args": args, "set": {p: params[p] for p in targets},
                         "result": calc.pretty(res), "warnings": res["warnings"], "doc": cu.doc})
        for k, v in params.items():
            if str(v).lower() == "auto":
                issues.append(CompileIssue("error", f"{path}.params.{k}", "'auto' but no calculator sets it"))
        return runs

    @staticmethod
    def _endpoint(ep: str, local_refs, path: str, issues, blk: BlockDef) -> list[PinRef]:
        """`U.IOVDD` names every pin called IOVDD (RP2040 has six); `R.1` names one pin by number."""
        key, _, pin = ep.partition(".")
        if key not in local_refs:
            if key in blk.parts:      # part disabled by `when`
                return []
            issues.append(CompileIssue("error", path, f"block '{blk.name}': unknown part key '{key}'"))
            return []
        ref, pdef = local_refs[key]
        named = [p for p in pdef.pins if p.name == pin and p.name != "~"]
        if not named:
            p = pdef.pin(pin)
            if p is None:
                issues.append(CompileIssue("error", path, f"{pdef.key} has no pin '{pin}'"))
                return []
            named = [p]
        return [PinRef(ref=ref, pin=p.number, function=p.name if p.name != "~" else "", type=p.type) for p in named]

    @staticmethod
    def _map_hint(d: dict, local_refs) -> dict:
        def m(x):
            if isinstance(x, str):
                key, dot, pin = x.partition(".")
                if key in local_refs:
                    return local_refs[key][0] + (dot + pin if dot else "")
            if isinstance(x, list):
                return [m(i) for i in x]
            return x
        return {k: m(v) for k, v in d.items()}

    @staticmethod
    def _merge(nets: dict[str, list[PinRef]], src: str, dst: str) -> None:
        if src in nets and src != dst:
            nets.setdefault(dst, []).extend(nets.pop(src))

    @staticmethod
    def _no_port_msg(inst_id, port, port_pins, exposed, mcu_part) -> str:
        """'X has no port P' with a way out: an MCU function name (SWDIO, USART2_TX) points at '@FUNC' and the
        pins that serve it; otherwise the closest port names, then the rest of the list."""
        import difflib
        avail = list(port_pins.get(inst_id, {})) + list(exposed.get(inst_id, {}))
        msg = f"'{inst_id}' has no port '{port}'"
        info = None
        if inst_id in mcu_part:
            pdef = mcu_part[inst_id]
            info = find_mcu(Component(ref="U", value=pdef.mpn or pdef.key))
        if info:
            pins = [n for n, fs in info.alt.items() if n in exposed.get(inst_id, {}) and _serves_function(info, fs, port)]
            if pins:
                return f"{msg}: '{port}' is a pin function, write '{inst_id}.@{port}' (served by {', '.join(pins[:6])})"
        close = difflib.get_close_matches(port, avail, n=4, cutoff=0.6)
        rest = [a for a in avail if a not in close]
        shown = close + rest[:max(0, 24 - len(close))]
        more = f", … {len(avail) - len(shown)} more" if len(avail) > len(shown) else ""
        hint = f"did you mean {', '.join(close)}? " if close else ""
        return f"{msg} ({hint}ports: {', '.join(shown)}{more})"

    @staticmethod
    def _match_functions(design, mcu_part, exposed, taken) -> dict:
        """All '@FUNC' endpoints of an MCU instance at once: a first-fit choice could take the only pin of a later
        request (STM32G031: SPI1_MOSI on PA2 left USART2_TX without a pin). Each endpoint is its own request, in
        connection order; it takes its first free candidate (first fit) and only when none is free moves an earlier
        request to another free candidate of its own (augmenting path). Without a conflict this is exactly first fit.
        Returns {(instance, function): [pins in endpoint order]}; an unmatched request is left to the first-fit
        resolver, which reports it."""
        reqs: dict[str, list[str]] = {}
        for endpoints in design.connections.values():
            for ep in endpoints:
                inst_id, _, port = ep.partition(".")
                if port.startswith("@") and inst_id in mcu_part:
                    reqs.setdefault(inst_id, []).append(port[1:])
        out: dict = {}
        for inst_id, funcs in reqs.items():
            pdef = mcu_part[inst_id]
            info = find_mcu(Component(ref="U", value=pdef.mpn or pdef.key))
            if not info:
                continue
            used = taken.get(inst_id, set())
            cands = [[n for n, fs in info.alt.items() if _serves_function(info, fs, f)
                      and n in exposed.get(inst_id, {}) and n not in used]
                     for f in funcs]
            owner: dict[str, int] = {}
            pin: dict[int, str] = {}

            def augment(k, seen):
                for n in cands[k]:                       # a free candidate first: first fit
                    if n not in owner:
                        owner[n], pin[k] = k, n
                        return True
                for n in cands[k]:                       # then move whoever holds one
                    if n in seen:
                        continue
                    seen.add(n)
                    j = owner[n]
                    if augment(j, seen | {n}):
                        owner[n], pin[k] = k, n
                        return True
                return False
            for k in range(len(funcs)):
                if not augment(k, set()):
                    pin.pop(k, None)
            for k, f in enumerate(funcs):
                out.setdefault((inst_id, f), []).append(pin.get(k))
        return out

    @staticmethod
    def _resolve_function(inst_id, func, mcu_part, exposed, taken, bound, path, issues) -> Optional[str]:
        if inst_id not in mcu_part:
            issues.append(CompileIssue("error", path, f"'@{func}' needs an MCU block; '{inst_id}' exposes no MCU"))
            return None
        pdef = mcu_part[inst_id]
        info = find_mcu(Component(ref="U", value=pdef.mpn or pdef.key))
        used = taken.setdefault(inst_id, set()) | {p for (i, p) in bound if i == inst_id}
        candidates = [name for name, fs in info.alt.items() if _serves_function(info, fs, func)] if info else []
        for name in candidates:
            if name in exposed.get(inst_id, {}) and name not in used:
                taken[inst_id].add(name)
                return name
        hidden = [n for n in candidates if n not in exposed.get(inst_id, {})]
        known = sorted({f for n, fs in (info.alt.items() if info else []) if n in exposed.get(inst_id, {})
                        for f in fs if f != "GPIO"})
        why = (f"candidates: {', '.join(candidates)}" + (f"; not exposed by the block: {', '.join(hidden)}" if hidden else "")
               if candidates else f"functions on this block: {', '.join(known[:40]) or 'none'}")
        issues.append(CompileIssue("error", path, f"no free pin with function {func} on {pdef.key} ({why})"))
        return None


def compile_design(design: Design | Path | str, library: Optional[Library] = None) -> CompiledDesign:
    if not isinstance(design, Design):
        design = Design.load(design)
    return Compiler(library).compile(design)
