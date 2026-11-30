"""Placement tools for the AI architect (function calling / MCP).

The model never produces coordinates. It reads what the netlist and the verified blocks
already say (hf_infer_constraints), adds intent only (edge sides, regions, apart,
relative), validates (hf_validate), places (hf_place) and makes conversational edits
(hf_modify). Every tool takes and returns plain JSON. See docs/LLM_PROTOCOL.md.

Parts may be named by designator (C3) or by block role (buck.CHF); roles survive
renumbering, so prefer them.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

INTENT_TYPES = ("edge", "region", "apart", "relative", "near", "diff_pair", "noisy", "thermal", "height")

_RULE_SCHEMA = {
    "type": "object",
    "description": "An intent rule. Never include x, y, rot or angles: the engine computes them.",
    "properties": {
        "type": {"type": "string", "enum": list(INTENT_TYPES)},
        "part": {"type": "string", "description": "designator or block role, e.g. usb.J"},
        "parts": {"type": "array", "items": {"type": "string"}},
        "side": {"type": "string", "enum": ["top", "right", "bottom", "left"], "description": "edge rules"},
        "frac": {"type": "array", "items": {"type": "number"}, "minItems": 4, "maxItems": 4,
                 "description": "region [x0, y0, x1, y1] as board fractions; left half = [0, 0, 0.5, 1]"},
        "hard": {"type": "boolean", "description": "region: must hold (default false = preference)"},
        "dmin": {"type": "number", "description": "apart: minimum courtyard distance, mm; thermal: distance "
                                                 "of a heat-sensitive part from every heat source (default 10)"},
        "target": {"type": "object", "properties": {"ref": {"type": "string"}, "pin": {"type": "string"}},
                   "description": "near/relative target part (and pin for near)"},
        "dmax": {"type": "number", "description": "near: maximum pad-to-pin distance, mm"},
        "dx": {"type": "number"}, "dy": {"type": "number"},
        "tol": {"type": "number", "description": "relative: tolerance, mm"},
        "max_mm": {"type": "number", "description": "height: tallest part allowed in the zone given by frac/rect "
                                                    "(under a lid, display or battery), mm"},
        "nets": {"type": "array", "items": {"type": "string"}, "description": "diff_pair nets"},
        "max_skew_mm": {"type": "number", "description": "diff_pair: allowed length difference (USB 2.0 high speed 3.8; "
                                                         "default 20 for USB full speed, no limit otherwise)"},
        "why": {"type": "string", "description": "one line: the user's reason"},
    },
    "required": ["type"],
}

_DESIGN = {"type": "string", "description": "path of the design file (*.design.yaml)"}
_SIZE = {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2,
         "description": "board size [w, h] mm; default: the design's board.size"}

TOOLS = [
    {"name": "hf_infer_constraints",
     "description": "What the engine already knows: block and netlist rules (do not restate them), part roles, "
                    "nets, edge parts, and questions only the user or the product context can answer.",
     "input_schema": {"type": "object", "properties": {"design": _DESIGN, "size": _SIZE}, "required": ["design"]}},
    {"name": "hf_validate",
     "description": "Validate proposed intent rules against the netlist, library and board before placing. "
                    "Rejected rules come back with a code and a fix; correct them and validate again (max 2 rounds).",
     "input_schema": {"type": "object", "properties": {"design": _DESIGN, "size": _SIZE,
                                                       "rules": {"type": "array", "items": _RULE_SCHEMA}},
                      "required": ["design", "rules"]}},
    {"name": "hf_place",
     "description": "Full placement (≈1 min): writes the KiCad board, reviews it, checks routability (with "
                    "automatic repair) and runs DRC. With route=true also routes the board (Freerouting + GND "
                    "pour, ≈2 min more) into <name>.routed.kicad_pcb. Returns status ok | needs_attention | "
                    "failed | invalid, violations and suggestions.",
     "input_schema": {"type": "object", "properties": {"design": _DESIGN, "size": _SIZE,
                                                       "rules": {"type": "array", "items": _RULE_SCHEMA},
                                                       "route": {"type": "boolean",
                                                                 "description": "route the placed board"}},
                      "required": ["design"]}},
    {"name": "hf_modify",
     "description": "Conversational edit of an existing placement (≈15 s): keeps the board, re-places the named "
                    "parts, the parts the new rules name and their neighbourhood. Falls back to a full placement "
                    "when the local edit would make the board worse.",
     "input_schema": {"type": "object", "properties": {
         "design": _DESIGN, "size": _SIZE, "rules": {"type": "array", "items": _RULE_SCHEMA},
         "changed": {"type": "array", "items": {"type": "string"}, "description": "parts to re-place"}},
         "required": ["design"]}},
]

SYSTEM_PROMPT = """You are HardForge's PCB placement assistant.
Never produce coordinates or rotations. First call hf_infer_constraints and do not restate the rules it
returns. Express only intent the netlist cannot know: connector edges (edge.side), functional areas (region),
separation (apart) and relative position (relative). Name parts by block role (usb.J) when you can.
Answer the `questions` from the conversation or ask the user. Validate with hf_validate and apply each
finding's `fix`; stop after two rounds and tell the user what could not be expressed.
Place with hf_place. On needs_attention or failed, explain the violations and suggestions briefly and
propose one trade-off (relax a rule, board size, sides) for the user to choose; never relax a rule yourself.
For small edits ("move the LED to the left", "keep the regulator away from the antenna") use hf_modify."""


def _load(design: str):
    from hardforge.circuit.compiler import Design, compile_design
    d = Design.load(Path(design))
    return d, compile_design(d)


def hf_infer_constraints(design: str, size: Optional[list] = None) -> dict:
    from hardforge.place import spec as P
    d, cd = _load(design)
    if not cd.ok:
        return {"ok": False, "errors": [i.message for i in cd.issues if i.severity == "error"]}
    sp = P.build_spec(cd, tuple(size) if size else None)
    findings = P.validate(sp, cd)
    roles = {f"{p.instance}.{p.key}": {"ref": ref, "value": p.value, "footprint": p.footprint}
             for ref, p in cd.parts.items()}
    questions = []
    if not (sp["board"].get("w") and sp["board"].get("h")):
        questions.append("Board size is not set: what are the maximum outline dimensions (mm)?")
    for r in sp["rules"]:
        if r["type"] == "edge" and not r.get("side"):
            p = cd.parts[r["part"]]
            questions.append(f"Which board edge should {r['part']} ({p.instance}.{p.key}, {p.value}) face? "
                             "(top/right/bottom/left, or leave it to the engine)")
    for f in findings:
        if f.code == "DECAP_UNCOVERED":
            questions.append(f"{f.message}: is it a decoupling capacitor that must sit at that pin?")
        elif f.code in ("BOARD_DENSE", "BOARD_AREA"):
            questions.append(f"{f.message}. Can the board grow or use both sides?")
    return {"ok": True, "board": sp["board"],
            "rules": [{"id": r["id"], "type": r["type"], "source": r["source"],
                       "summary": _summary(r)} for r in sp["rules"]],
            "roles": roles,
            "nets": [{"name": n["name"], "kind": n["kind"]} for n in sp["nets"]],
            "findings": [vars(f) for f in findings], "questions": questions,
            "note": "These rules are already applied; add only intent (edge side, region, apart, relative)."}


def hf_validate(design: str, rules: list, size: Optional[list] = None) -> dict:
    from hardforge.place import spec as P
    d, cd = _load(design)
    sp = P.build_spec(cd, tuple(size) if size else None)
    base = P.validate(sp, cd)
    n0 = len(sp["rules"])
    findings = P.merge_llm_rules(sp, rules, cd, source="llm")
    accepted = [{"id": r["id"], "summary": _summary(r)} for r in sp["rules"][n0:]]
    new = [vars(f) for f in findings if vars(f) not in [vars(b) for b in base]]
    errors = [f for f in new if f["rule"].startswith("llm") or f["severity"] == "error"]
    return {"ok": not errors, "accepted": accepted, "rejected": errors,
            "board": [vars(f) for f in base if f.code.startswith("BOARD")]}


def hf_place(design: str, rules: Optional[list] = None, size: Optional[list] = None,
             out_dir: Optional[str] = None, route: bool = False) -> dict:
    from hardforge.place import flow
    return _compact(flow.run(Path(design), out_dir=Path(out_dir) if out_dir else None,
                             size=tuple(size) if size else None, rules=rules or None, rules_source="llm",
                             route=route))


def hf_modify(design: str, rules: Optional[list] = None, changed: Optional[list] = None,
              size: Optional[list] = None, out_dir: Optional[str] = None) -> dict:
    from hardforge.place import flow
    return _compact(flow.run(Path(design), out_dir=Path(out_dir) if out_dir else None,
                             size=tuple(size) if size else None, rules=rules or None, rules_source="llm",
                             changed=list(changed or [])))


def call(name: str, args: dict) -> dict:
    fn = {"hf_infer_constraints": hf_infer_constraints, "hf_validate": hf_validate,
          "hf_place": hf_place, "hf_modify": hf_modify}.get(name)
    if fn is None:
        return {"ok": False, "error": f"unknown tool {name}"}
    return fn(**args)


def _summary(r: dict) -> str:
    t = r["type"]
    if t == "near":
        tg = r.get("target") or {}
        return f"{r.get('part')} ≤ {r.get('dmax')} mm from {tg.get('ref')}{'.' + str(tg['pin']) if tg.get('pin') else ''}"
    if t == "edge":
        return f"{r.get('part')} on {r.get('side') or 'an'} edge"
    if t == "apart":
        return f"{' ↔ '.join(r['parts'])} ≥ {r.get('dmin')} mm"
    if t == "relative":
        return f"{r['part']} at ({r.get('dx', 0)}, {r.get('dy', 0)}) mm from {r['target']['ref']}"
    if t == "region":
        return f"{'/'.join(r['parts'])} in {r.get('frac') or r.get('rect')}{' (hard)' if r.get('hard') else ''}"
    if t == "height":
        return f"parts ≤ {r.get('max_mm')} mm in {r.get('frac') or r.get('rect')}"
    if t == "thermal":
        return f"{r.get('part')} ≥ {r.get('dmin', 10)} mm from heat sources"
    if t == "diff_pair":
        return "/".join(r.get("nets", []))
    return f"{t} {'/'.join(r.get('parts', []))}".strip()


def _compact(rep: dict) -> dict:
    """What the model needs to decide its next step, without the full board dump."""
    if rep.get("status") == "invalid":
        return rep
    rc = rep.get("route_check") or {}
    out = {"status": rep["status"], "violations": rep["violations"], "suggestions": rep["suggestions"],
           "metrics": {"review": f"{rep['review']['passed']}/{rep['review']['total']}",
                       "fits": rep["fits"], "courtyard_utilisation": rep["courtyard_utilisation"],
                       "signal_hpwl_mm": (rep.get("placement") or {}).get("breakdown", {}).get("signal_hpwl_mm"),
                       "routable": f"{rc.get('routed')}/{rc.get('connections')}" if rc else None,
                       "vias": rc.get("vias")},
           "dropped_rules": [f for f in rep["spec"]["findings"] if f["rule"].startswith(("llm", "user"))],
           "auto_repairs": rep["auto_repairs"], "files": {"pcb": rep["pcb"], "preview": rep["preview"]}}
    if rep.get("eco"):
        out["eco"] = rep["eco"]
    if rep.get("emc"):
        out["emc"] = {"passed": rep["emc"]["passed"], "total": rep["emc"]["total"],
                      "failed": [c for c in rep["emc"]["checks"] if not c["ok"]][:6]}
    if rep.get("cad"):
        out["cad"] = {"zip": rep["cad"]["zip"], "status": rep["cad"]["status"], "warnings": rep["cad"]["warnings"]}
    rt = rep.get("routing")
    if rt:
        out["routing"] = {k: rt.get(k) for k in ("ok", "skipped", "error", "unconnected", "unconnected_nets",
                                                 "errors", "violations", "seconds", "variant", "current", "diff_pairs", "heat", "gnd_rescue", "router_failed",
                                                 "finish", "open_connections") if k in rt}
        out["files"]["routed_pcb"] = rt.get("pcb")
        if rep.get("route_repairs"):
            out["route_repairs"] = rep["route_repairs"]
    fb = rep.get("fab")
    if fb:
        out["fab"] = {k: fb.get(k) for k in ("status", "errors", "warnings", "outline_mm", "bom_lines", "placements")}
        out["files"].update(fb.get("files", {}))
    return out
