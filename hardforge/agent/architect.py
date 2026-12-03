"""M1.5 AI Architect: natural-language request → design YAML (blocks + connections), with a
compile/check repair loop.

The model works only with the block library: it lists blocks, reads their ports/params,
writes a design, checks it with the compiler and fixes what the compiler reports, then
submits it. Submission is gated in code: a design that does not compile is returned to the
model as a tool error, never written. Coordinates are not part of a design (placement is the
engine's job, see docs/LLM_PROTOCOL.md). A block the library lacks can be proposed
(hf_propose_block): it is validated and saved for the user's approval, never used directly.

Runs on the Claude Messages API with a manual tool loop (the loop owns the submit gate and the
turn limit). Needs credentials the Anthropic SDK can resolve (ANTHROPIC_API_KEY or an
`ant auth login` profile). `client` can be injected for tests.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import yaml

from hardforge.core import yamlio

MODEL = "claude-opus-5-5"
MAX_TURNS = 24

SYSTEM = """You design electronics boards for HardForge from a user's request.

A design is YAML with: name (snake_case), description, board (optional: size [w, h] mm, layers 2|4,
fab, edges {instance: top|right|bottom|left}), blocks {instance_id: {block, params?, ports?}} and
connections {NET_NAME: ["instance.PORT", ...]}. Ports bind a block to a net either in the block's
`ports:` map ({PORT: NET}) or in `connections`; every endpoint in `connections` is "instance.PORT"
(a bare net name such as "GND" is not an endpoint: bind GND through `ports:`), and a port takes one net. Blocks that expose a microcontroller's pins accept
"instance.PIN_NAME" or "instance.@FUNCTION" (e.g. "mcu.@I2C1_SCL") as an endpoint; the compiler
then picks a free pin with that function.

Work like this:
1. hf_list_blocks to see the library; hf_block_info for each block you plan to use.
2. Write the design, then hf_check_design. Fix every error it reports and check again.
3. hf_submit_design once it compiles with no errors. Warnings you keep must be explained.
4. Finish with a short summary for the user, in English: blocks used, key parameter choices, and every
   assumption you made about things the request did not say (voltages, currents, connectors).

Rules:
- Use only library blocks. If the request needs a function no block covers, say so in the
  summary; you may draft one with hf_propose_block (it goes to the user for approval and must
  not appear in the design). Its format is a library block: parts are {REF: {part: NAME, value: ...}},
  nets {NET: [REF.PIN, ...]}; submit the rest of the design separately with hf_submit_design.
- Never invent coordinates, angles or part positions: placement is done by the engine.
- Put currents the user states into block parameters that take them (e.g. iout, i_vbus).
- Choose parts by the electrical facts, and say why in the summary: field wiring up to 50 V uses
  terminal_3pin_lv (terminal_3pin is a mains/relay-contact terminal with 3 mm high-voltage clearance);
  inputs that can see 24 V industrial or automotive transients need a regulator rated well above the TVS
  clamp (buck_lmr36510, 65 V) behind input_protection_auto with the matching tvs; a linear regulator
  only where its calc stays cool (read the ldo.thermal result, prefer a buck otherwise).
- Before reading a regulator's calc, set its input range to the real source (vin_max/vin_min): a single
  Li-ion cell is 3.0-4.2 V, so 3.3 V from a cell is a low-dropout LDO with vin_max 4.2 (a buck cannot
  regulate when the cell is near or below its output); USB is 5 V; set iout to the real load current.
- Pick the most routable MCU package that fits: for an STM32G431 design that needs no more than
  about 20 signal pins, use stm32g431k_min (LQFP32, 0.8 mm leads route cleanly); stm32g431_min (QFN48,
  0.5 mm) only when more pins are needed. Name pins that exist on the chosen package (hf_block_info).
- Treat calc warnings as design findings: fix them with a parameter or part choice, or explain them.
- When the message gives a current design and a change request, change only what the request needs,
  keep instance ids, net names and everything else as they are, and submit the whole updated design.
  The summary then lists exactly what changed.
- Example of a valid design:
{example}
"""


def _example() -> str:
    """The BM1 reference design, shipped inside the package (an installed copy has no examples/)."""
    p = Path(__file__).resolve().parents[1] / "library" / "examples" / "bm1.design.yaml"
    return p.read_text() if p.exists() else ""


TOOLS = [
    {"name": "hf_list_blocks", "description": "List the block library, one line per block: name, title, first sentence, ports ('?' = optional), params. Read hf_block_info before using a block: its full description carries the selection guidance.",
     "input_schema": {"type": "object", "properties": {}, "additionalProperties": False}, "strict": True},
    {"name": "hf_block_info",
     "description": "Full definition of one block: ports, params with defaults, parts, and for blocks that "
                    "expose a microcontroller the pin names and pin functions usable as endpoints.",
     "input_schema": {"type": "object", "properties": {"name": {"type": "string"}},
                      "required": ["name"], "additionalProperties": False}, "strict": True},
    {"name": "hf_check_design",
     "description": "Compile a design (YAML text) and return errors and warnings with their paths. "
                    "Does not write anything.",
     "input_schema": {"type": "object", "properties": {"yaml": {"type": "string"}},
                      "required": ["yaml"], "additionalProperties": False}, "strict": True},
    {"name": "hf_submit_design",
     "description": "Submit the final design (YAML text). Refused with the errors if it does not compile or "
                    "a design-rule check (check_errors: pin mux, flyback diode, ...) fails; written to the "
                    "output file otherwise.",
     "input_schema": {"type": "object", "properties": {"yaml": {"type": "string"}},
                      "required": ["yaml"], "additionalProperties": False}, "strict": True},
    {"name": "hf_propose_block",
     "description": "Draft a new library block (YAML in the library's block format) for a function no block "
                    "covers. It is validated and saved for the user's approval; it cannot be used in this design.",
     "input_schema": {"type": "object", "properties": {"yaml": {"type": "string"}, "why": {"type": "string"}},
                      "required": ["yaml", "why"], "additionalProperties": False}, "strict": True},
]


@dataclass
class ArchitectResult:
    status: str                         # ok | failed
    design_path: Optional[str] = None
    summary: str = ""
    turns: int = 0
    checks: int = 0
    proposals: list[str] = field(default_factory=list)
    error: str = ""
    usage: dict = field(default_factory=dict)


def _compile(text: str) -> tuple[Any, dict]:
    """(compiled or None, report) for design YAML text."""
    from hardforge.circuit.compiler import Design, compile_design
    try:
        data = yamlio.loads(text)
        design = Design(**data)
    except Exception as e:                      # YAML or schema error: report it like a compile error
        return None, {"ok": False, "errors": [{"path": "(design)", "message": f"{type(e).__name__}: {e}"}]}
    cd = compile_design(design)
    rep = {"ok": cd.ok,
           "errors": [{"path": i.path, "message": i.message} for i in cd.issues if i.severity == "error"],
           "warnings": [{"path": i.path, "message": i.message} for i in cd.issues if i.severity == "warning"]}
    if cd.ok:
        rep.update({"parts": len(cd.parts), "nets": len(cd.board.nets), "pin_assignments": cd.pin_assignments,
                    # one line per calculator run, so the architect can read results (ldo.thermal Tj, buck ripple)
                    "calcs": {inst: [f"{c['fn']}: " + ", ".join(f"{k} {v}" for k, v in (c.get("result") or {}).items())
                                     for c in runs] for inst, runs in cd.calcs.items() if runs}})
        from hardforge.eda.checks import run_checks
        try:
            found = run_checks(cd.board)
        except Exception as e:                  # a checker crash must not hide the compile result
            found, rep["check_crash"] = [], f"{type(e).__name__}: {e}"
        # design-rule findings (pin mux, flyback diode, I2C pull-ups, ...): errors refuse a submission
        rep["check_errors"] = [{"code": f.code, "message": f.message, "fix": f.suggestion}
                               for f in found if f.severity == "error"]
        rep["check_warnings"] = [{"code": f.code, "message": f.message} for f in found if f.severity == "warning"]
    return cd, rep


def _block_info(name: str) -> dict:
    from hardforge.circuit.library import default_library
    lib = default_library()
    b = lib.block(name)
    info = {**b.summary(), "parts": {k: v.part for k, v in b.parts.items()},
            "currents": b.currents, "placement": b.placement}
    if b.expose and b.expose in b.parts:
        pdef = lib.part(b.parts[b.expose].part)
        used = {ep.split(".", 1)[1] for eps in b.nets.values() for ep in eps if ep.startswith(b.expose + ".")}
        info["exposed_pins"] = [p.name for p in pdef.pins if p.name not in used and p.number not in used]
        keep = list(getattr(b, "keep_exposed", None) or [])
        if keep:                                           # internal nets still reachable as instance.NAME
            info["exposed_nets"] = keep
            info["exposed_pins"] += [k for k in keep if k not in info["exposed_pins"]]
        from hardforge.core.model import Component
        from hardforge.eda.mcu_db import find_mcu          # pin functions for "@FUNC" endpoints
        m = find_mcu(Component(ref="U", value=pdef.mpn or pdef.key))
        if m is not None:
            info["functions"] = sorted({f for fs in m.alt.values() for f in fs})
            if m.gpio_matrix:
                info["note"] = "GPIO matrix: peripheral signals can go to any free GPIO; name the pin directly"
    return info


def _short(msg: str, n: int = 160) -> str:
    """One display line: '(available: …)' lists and long tails cut."""
    msg = msg.split(" (available:")[0]
    return msg if len(msg) <= n else msg[:n - 1] + "…"


def _step_info(name: str, args, result: str) -> dict:
    """A short, display-safe digest of one tool step."""
    try:
        if name in ("hf_check_design", "hf_submit_design"):
            r = json.loads(result)
            errs = r.get("errors") or []
            return {"ok": bool(r.get("ok")), "parts": r.get("parts"), "nets": r.get("nets"),
                    "errors": [_short(f"{e.get('path')}: {e.get('message')}") for e in errs[:3]]}
        if name == "hf_block_info":
            return {"block": str(dict(args).get("name", ""))[:80]}
        if name == "hf_propose_block":
            return {"why": str(dict(args).get("why", ""))[:200]}
    except Exception:
        pass
    return {}


class Architect:
    def __init__(self, out: Path, client=None, model: str = MODEL, max_turns: int = MAX_TURNS,
                 effort: str = "high", log=None, on_event=None):
        self.out = Path(out)
        self.on_event = on_event or (lambda ev: None)     # live progress for the studio (tool steps, text)
        self.model, self.max_turns, self.effort = model, max_turns, effort
        self.log = log or (lambda *_: None)
        if client is None:
            from hardforge.agent.providers import client_for
            client = client_for(model)
        self.client = client
        self.submitted: Optional[str] = None
        self.checks = 0
        self.proposals: list[str] = []

    # ---------------- tools
    def run_tool(self, name: str, args: dict) -> tuple[str, bool]:
        """(result text, is_error)."""
        try:
            if name == "hf_list_blocks":
                from hardforge.circuit.library import default_library
                lib = default_library()
                return "\n".join(b.catalog_line() for b in lib.blocks.values()), False
            if name == "hf_block_info":
                return json.dumps(_block_info(args["name"]), ensure_ascii=False, default=str), False
            if name == "hf_check_design":
                self.checks += 1
                _, rep = _compile(args["yaml"])
                return json.dumps(rep, ensure_ascii=False), False
            if name == "hf_submit_design":
                self.checks += 1
                cd, rep = _compile(args["yaml"])
                if not rep["ok"] or rep.get("check_errors"):
                    return json.dumps({"submitted": False, **rep}, ensure_ascii=False), True
                self.out.parent.mkdir(parents=True, exist_ok=True)
                self.out.write_text(args["yaml"].rstrip() + "\n", encoding="utf-8")
                self.submitted = str(self.out)
                return json.dumps({"submitted": True, "path": str(self.out), **rep}, ensure_ascii=False), False
            if name == "hf_propose_block":
                from hardforge.circuit.library import BlockDef
                b = BlockDef(**yamlio.loads(args["yaml"]))
                d = self.out.parent / "proposed_blocks"
                d.mkdir(parents=True, exist_ok=True)
                p = d / f"{b.name}.yaml"
                p.write_text(f"# proposal (awaiting approval): {args['why']}\n" + args["yaml"].rstrip() + "\n",
                             encoding="utf-8")
                self.proposals.append(str(p))
                return json.dumps({"saved": str(p), "status": "awaiting user approval"}), False
            return f"unknown tool {name}", True
        except Exception as e:
            return f"{type(e).__name__}: {e}", True

    # ---------------- loop
    def run(self, request: str, base: Optional[str] = None) -> ArchitectResult:
        """base: the current design YAML (edit mode: the request is a change to it)."""
        system = [{"type": "text", "text": SYSTEM.replace("{example}", _example()),
                   "cache_control": {"type": "ephemeral"}}]
        content = request if not base else (
            "Current design:\n```yaml\n" + base.rstrip() + "\n```\n\nChange request: " + request)
        messages: list[dict] = [{"role": "user", "content": content}]
        usage = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0, "billed_usd": 0}
        resp = None
        for turn in range(1, self.max_turns + 1):
            resp = self.client.beta.messages.create(
                model=self.model, max_tokens=16000, system=system, tools=TOOLS, messages=messages,
                thinking={"type": "adaptive"}, output_config={"effort": self.effort},
                betas=["server-side-fallback-2026-07-01"], fallbacks="default")
            for k in usage:
                usage[k] += getattr(resp.usage, k, 0) or 0
            if resp.stop_reason == "refusal":
                return ArchitectResult("failed", self.submitted, turns=turn, checks=self.checks,
                                       proposals=self.proposals, usage=usage,
                                       error=f"model declined the request: {getattr(resp, 'stop_details', None)}")
            messages.append({"role": "assistant", "content": resp.content})   # unchanged (thinking blocks)
            if resp.stop_reason == "pause_turn":
                continue
            calls = [b for b in resp.content if b.type == "tool_use"]
            if resp.stop_reason == "max_tokens" and not calls:
                messages.append({"role": "user", "content": "Your reply was cut off. Continue."})
                continue
            if not calls:
                break
            results = []
            for b in resp.content:
                if b.type == "text" and b.text.strip():
                    self.on_event({"type": "text", "turn": turn, "text": b.text.strip()[:600]})
            for c in calls:
                text, err = self.run_tool(c.name, dict(c.input))
                self.log(turn, c.name, err)
                self.on_event({"type": "tool", "turn": turn, "tool": c.name, "error": err, **_step_info(c.name, c.input, text)})
                results.append({"type": "tool_result", "tool_use_id": c.id, "content": text,
                                **({"is_error": True} if err else {})})
            messages.append({"role": "user", "content": results})
        else:
            return ArchitectResult("failed", self.submitted, turns=self.max_turns, checks=self.checks,
                                   proposals=self.proposals, usage=usage, error="turn limit reached")
        summary = "\n".join(b.text for b in resp.content if b.type == "text").strip()
        if not self.submitted:
            return ArchitectResult("failed", None, summary, turn, self.checks, self.proposals,
                                   "the model finished without submitting a design that compiles", usage)
        return ArchitectResult("ok", self.submitted, summary, turn, self.checks, self.proposals, usage=usage)


def run_service(out: Path, request: str, base: Optional[str] = None, client=None, on_event=None,
                log=None) -> tuple["ArchitectResult", str]:
    """Studio/service entry: the primary service model, then the fallback model when the first one errors or
    ends without a design (and without block proposals, which are a valid answer). Returns (result, model).
    An injected `client` (tests) runs once on it."""
    from hardforge.agent.providers import has_credentials, service_models
    if client is not None:
        return Architect(out, client=client, on_event=on_event, log=log).run(request, base=base), MODEL
    res, model = ArchitectResult("failed", error="no model with credentials configured"), ""
    for model in [m for m in service_models() if has_credentials(m)]:
        try:
            res = Architect(out, model=model, on_event=on_event, log=log).run(request, base=base)
        except Exception as e:                     # provider outage, rate limit after retries, bad key
            res = ArchitectResult("failed", error=f"{model}: {type(e).__name__}: {e}")
            continue
        if res.status == "ok" or res.proposals:
            break
    return res, model
