"""Faz C Blocksmith: datasheet → library block draft, gated by the automatic block checks.

The model reads the part's datasheet (PDF as a document block, or text), looks the part up in the
official KiCad libraries, writes catalog entries (symbol, footprint, pins copied from the symbol) and a
block (application circuit from the datasheet: decoupling, passives with values, ports, params, calcs,
placement rules), runs the checks (`blockcheck.check_block`) and fixes what they report. Submission
is refused in code until every error-level check passes; the result is a *proposal* that a human
approves (`Proposals`), never a library change by itself.

Same Messages API pattern as the Architect (manual tool loop: the loop owns the submit gate).
"""
from __future__ import annotations

import base64
import json
import re
import shutil
import time
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Optional

from hardforge.core import yamlio

MODEL = "claude-opus-5-5"
MAX_TURNS = 30

SYSTEM = """You add parts to the HardForge block library from datasheets.

A block is a verified, parametric sub-circuit (the datasheet's typical application) that a design
instantiates by name. Block YAML fields:
  name (snake_case, unique), title, description (cite datasheet values you used: capacitor values,
  resistor formulas, limits), params {name: {default, choices?, type?, doc}},
  ports {NAME: power_in|power_out|ground|signal|passive, or {type, optional: true, if_unbound: no_connect}},
  expose: <part key> (only for microcontrollers: their free pins become ports),
  parts {KEY: {part: <catalog key>, value?: "...", when?: "{bool_param}" or "!{bool_param}"}},
  nets {NET: ["KEY.PIN_NAME_or_NUMBER", ...]} (a net named like a port is that port),
  calc [{fn, args, set?, doc}] (only calculators that exist: buck.feedback, buck.inductor, buck.stage,
  buck.vout_check, led.resistor, led.current, ldo.thermal, shunt.design, opto.input, mosfet.lowside),
  currents {NET: "amps expression"}, placement [{rule: near, part, to: "KEY.PIN", max_mm}, ...].
Values and keys use "{param}" templates.

Catalog entries (parts YAML) map a key to: symbol ("Lib:Name" from the official KiCad 9 libraries),
footprint ("Lib:Name"), prefix (U, R, C, D, Q, J, L, Y ...), mpn, description and pins
["<number> <name> <type>", ...]. Copy pin lines exactly from hf_symbol_pins; never type them yourself.
Exception: a part with more than two pins that the symbol leaves unnamed ("~"). To name one, take the pin numbers
from the datasheet's pin drawing and add pins_source: "<datasheet, figure>"; if you cannot see it, leave "~" and say so.
Reuse generic catalog parts for passives (R, C, C_0805, C_1206, C_0402, R_0402, R_1206, LED, ...).

Work like this:
1. hf_search_symbols for the part (try the MPN and its family name); hf_symbol_pins for the match.
   If the official library has no symbol, stop and say so: the library uses official symbols only.
2. hf_find_footprints when the symbol has no default footprint or the package differs.
3. hf_example_block to see one or two existing blocks of a similar kind.
4. Write the parts YAML (only new entries) and the block YAML; hf_check_block; fix every error.
5. hf_submit_block when the checks pass. Then a short summary for the reviewer: what the block
   contains, datasheet values used, and every assumption or open question.

Rules: follow the datasheet's recommended circuit (decoupling at every supply pin, required pull-ups,
strap pins, exposed pads to ground). Do not invent pins, packages or values the datasheet does not give;
say what is uncertain. Never add coordinates.
"""

TOOLS = [
    {"name": "hf_search_symbols", "description": "Search the official KiCad symbol libraries by name "
     "(case-insensitive substring). Returns up to 30 'Lib:Name' ids with their default footprint.",
     "input_schema": {"type": "object", "properties": {"query": {"type": "string"}},
                      "required": ["query"], "additionalProperties": False}, "strict": True},
    {"name": "hf_symbol_pins", "description": "Catalog pin lines and default footprint of one official symbol.",
     "input_schema": {"type": "object", "properties": {"lib_id": {"type": "string"}},
                      "required": ["lib_id"], "additionalProperties": False}, "strict": True},
    {"name": "hf_find_footprints", "description": "Search official KiCad footprints by name substring "
     "(e.g. 'SOIC-8_3.9x4.9', 'QFN-24'). Returns up to 30 'Lib:Name' ids.",
     "input_schema": {"type": "object", "properties": {"query": {"type": "string"}},
                      "required": ["query"], "additionalProperties": False}, "strict": True},
    {"name": "hf_example_block", "description": "The YAML of an existing library block (name), or the list of "
     "block names and catalog keys when name is empty.",
     "input_schema": {"type": "object", "properties": {"name": {"type": "string"}},
                      "required": ["name"], "additionalProperties": False}, "strict": True},
    {"name": "hf_check_block", "description": "Run the library gate on a draft: catalog entries against the "
     "official symbols, schema, compile in a test design, decoupling, placement rules, ERC. Writes nothing.",
     "input_schema": {"type": "object", "properties": {"block_yaml": {"type": "string"}, "parts_yaml": {"type": "string"}},
                      "required": ["block_yaml", "parts_yaml"], "additionalProperties": False}, "strict": True},
    {"name": "hf_submit_block", "description": "Submit the draft for human review. Refused with the failed checks "
     "unless every error-level check passes.",
     "input_schema": {"type": "object", "properties": {"block_yaml": {"type": "string"}, "parts_yaml": {"type": "string"},
                                                       "notes": {"type": "string"}},
                      "required": ["block_yaml", "parts_yaml", "notes"], "additionalProperties": False}, "strict": True},
]


# ---------------------------------------------------------------- library lookups (no model involved)
@lru_cache(maxsize=1)
def _symbol_index() -> list[tuple[str, str]]:
    """[(lib_id, default footprint)] for every top-level symbol of the official libraries."""
    from hardforge.eda.kicad_lib import symbol_dir
    root = symbol_dir()
    out = []
    if root is None:
        return out
    sym_re = re.compile(r'^\t\(symbol "([^"]+)"')
    fp_re = re.compile(r'\(property "Footprint" "([^"]*)"')
    for f in sorted(Path(root).glob("*.kicad_sym")):
        lib, cur = f.stem, None
        for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
            m = sym_re.match(line)
            if m:
                cur = m.group(1)
                out.append((f"{lib}:{cur}", ""))
                continue
            if cur and out and out[-1][0].endswith(":" + cur) and not out[-1][1]:
                fm = fp_re.search(line)
                if fm:
                    out[-1] = (out[-1][0], fm.group(1))
    return out


def search_symbols(query: str, limit: int = 30) -> list[dict]:
    q = query.lower().strip()
    hits = [(i, fp) for i, fp in _symbol_index() if q and q in i.lower()]
    hits.sort(key=lambda h: (not h[0].lower().split(":", 1)[1].startswith(q), len(h[0])))
    return [{"lib_id": i, "footprint": fp} for i, fp in hits[:limit]]


@lru_cache(maxsize=1)
def _footprint_index() -> list[str]:
    from hardforge.eda.kicad_lib import footprint_dir
    root = footprint_dir()
    if root is None:
        return []
    return sorted(f"{d.stem}:{f.stem}" for d in Path(root).glob("*.pretty") for f in d.glob("*.kicad_mod"))


def find_footprints(query: str, limit: int = 30) -> list[str]:
    q = query.lower().strip()
    return [f for f in _footprint_index() if q and q in f.lower()][:limit]


# ---------------------------------------------------------------- proposals (human approval)
class Proposals:
    """<root>/library_proposals/<name>/ {block.yaml, parts.yaml, report.json, meta.json}; approve copies the
    block and its catalog entries into <root>/library_approved/ (a library extra dir, see HF_LIBRARY_DIRS)."""

    def __init__(self, root: Path):
        self.root = Path(root) / "library_proposals"
        self.approved = Path(root) / "library_approved"
        self.root.mkdir(parents=True, exist_ok=True)

    def save(self, block_yaml: str, parts_yaml: str, report: dict, meta: dict) -> Path:
        name = report.get("block") or "block"
        d = self.root / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "block.yaml").write_text(block_yaml.rstrip() + "\n", encoding="utf-8")
        (d / "parts.yaml").write_text((parts_yaml or "").rstrip() + "\n", encoding="utf-8")
        (d / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
        (d / "meta.json").write_text(json.dumps({"status": "pending", "created": time.time(), **meta},
                                                ensure_ascii=False, indent=1), encoding="utf-8")
        return d

    def list(self) -> list[dict]:
        out = []
        for d in sorted(p for p in self.root.iterdir() if (p / "meta.json").exists()):
            meta = json.loads((d / "meta.json").read_text())
            rep = json.loads((d / "report.json").read_text())
            out.append({"name": d.name, **meta, "ok": rep.get("ok"), "errors": rep.get("errors"),
                        "warnings": rep.get("warnings")})
        return out

    def get(self, name: str) -> Optional[dict]:
        d = self.root / name
        if not re.fullmatch(r"[a-z0-9_]+", name or "") or not (d / "meta.json").exists():
            return None
        return {"name": name, "meta": json.loads((d / "meta.json").read_text()),
                "report": json.loads((d / "report.json").read_text()),
                "block_yaml": (d / "block.yaml").read_text(), "parts_yaml": (d / "parts.yaml").read_text()}

    def decide(self, name: str, approve: bool, reviewer: str = "", note: str = "") -> dict:
        from hardforge.agent.blockcheck import check_block
        p = self.get(name)
        if p is None:
            raise KeyError(name)
        if approve:
            rep = check_block(p["block_yaml"], p["parts_yaml"])          # re-check against today's library
            if not rep["ok"]:
                raise ValueError("draft no longer passes the checks: " +
                                 "; ".join(c["detail"] for c in rep["checks"] if not c["ok"])[:500])
            (self.approved / "blocks").mkdir(parents=True, exist_ok=True)
            shutil.copy(self.root / name / "block.yaml", self.approved / "blocks" / f"{name}.yaml")
            new = yamlio.loads(p["parts_yaml"]) or {}
            if new:
                pf = self.approved / "parts.yaml"
                cur = yamlio.load(pf) if pf.exists() else {}
                cur.update(new)
                import yaml
                pf.write_text(yaml.safe_dump(cur, sort_keys=False, allow_unicode=True), encoding="utf-8")
            from hardforge.circuit.library import default_library
            default_library.cache_clear()
        meta = {**p["meta"], "status": "approved" if approve else "rejected", "decided": time.time(),
                "reviewer": reviewer, "review_note": note}
        (self.root / name / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
        return meta


# ---------------------------------------------------------------- agent
@dataclass
class BlocksmithResult:
    status: str                         # ok | failed
    proposal: Optional[str] = None      # proposal directory
    summary: str = ""
    turns: int = 0
    checks: int = 0
    error: str = ""
    usage: dict = field(default_factory=dict)


class Blocksmith:
    def __init__(self, proposals: Proposals, client=None, model: str = MODEL, max_turns: int = MAX_TURNS,
                 effort: str = "high", on_event=None):
        self.proposals, self.model, self.max_turns, self.effort = proposals, model, max_turns, effort
        self.on_event = on_event or (lambda ev: None)
        if client is None:
            from hardforge.agent.providers import client_for
            client = client_for(model)
        self.client = client
        self.checks = 0
        self.saved: Optional[Path] = None
        self.meta: dict = {}

    def run_tool(self, name: str, args: dict) -> tuple[str, bool]:
        from hardforge.agent.blockcheck import check_block
        try:
            if name == "hf_search_symbols":
                return json.dumps(search_symbols(args["query"])), False
            if name == "hf_symbol_pins":
                from hardforge.eda.kicad_lib import load_symbol, official_pin_lines
                sym = load_symbol(args["lib_id"])
                if sym is None:
                    return f"no official symbol {args['lib_id']}", True
                return json.dumps({"lib_id": args["lib_id"], "footprint": sym.properties.get("Footprint", ""),
                                   "pins": official_pin_lines(args["lib_id"])}), False
            if name == "hf_find_footprints":
                return json.dumps(find_footprints(args["query"])), False
            if name == "hf_example_block":
                from hardforge.circuit.library import LIB_DIR, default_library
                n = (args.get("name") or "").strip()
                if not n:
                    lib = default_library()
                    return json.dumps({"blocks": sorted(lib.blocks), "parts": sorted(lib.parts)}), False
                p = LIB_DIR / "blocks" / f"{n}.yaml"
                return (p.read_text(), False) if re.fullmatch(r"[a-z0-9_]+", n) and p.exists() else (f"no block {n}", True)
            if name in ("hf_check_block", "hf_submit_block"):
                self.checks += 1
                rep = check_block(args["block_yaml"], args.get("parts_yaml") or "")
                if name == "hf_check_block":
                    return json.dumps(rep, ensure_ascii=False), False
                if not rep["ok"]:
                    return json.dumps({"submitted": False, **rep}, ensure_ascii=False), True
                self.saved = self.proposals.save(args["block_yaml"], args.get("parts_yaml") or "", rep,
                                                 {**self.meta, "notes": args.get("notes", "")})
                return json.dumps({"submitted": True, "status": "awaiting human approval", **rep}, ensure_ascii=False), False
            return f"unknown tool {name}", True
        except Exception as e:
            return f"{type(e).__name__}: {e}", True

    def run(self, request: str, datasheet: Optional[Path] = None, datasheet_text: str = "") -> BlocksmithResult:
        system = [{"type": "text", "text": SYSTEM, "cache_control": {"type": "ephemeral"}}]
        content: list[dict] = []
        if datasheet is not None and Path(datasheet).suffix.lower() == ".pdf":
            content.append({"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
                            "data": base64.standard_b64encode(Path(datasheet).read_bytes()).decode()},
                            "cache_control": {"type": "ephemeral"}})
        elif datasheet is not None:
            datasheet_text = Path(datasheet).read_text(encoding="utf-8", errors="replace")
        if datasheet_text:
            content.append({"type": "text", "text": "Datasheet:\n" + datasheet_text})
        content.append({"type": "text", "text": request})
        self.meta = {"request": request[:500], "datasheet": Path(datasheet).name if datasheet else ""}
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
                return BlocksmithResult("failed", None, turns=turn, checks=self.checks, usage=usage,
                                        error=f"model declined the request: {getattr(resp, 'stop_details', None)}")
            messages.append({"role": "assistant", "content": resp.content})
            if resp.stop_reason == "pause_turn":
                continue
            calls = [b for b in resp.content if b.type == "tool_use"]
            if resp.stop_reason == "max_tokens" and not calls:
                messages.append({"role": "user", "content": "Your reply was cut off. Continue."})
                continue
            if not calls:
                break
            for b in resp.content:
                if b.type == "text" and b.text.strip():
                    self.on_event({"type": "text", "turn": turn, "text": b.text.strip()[:600]})
            results = []
            for c in calls:
                text, err = self.run_tool(c.name, dict(c.input))
                self.on_event({"type": "tool", "turn": turn, "tool": c.name, "error": err})
                results.append({"type": "tool_result", "tool_use_id": c.id, "content": text,
                                **({"is_error": True} if err else {})})
            messages.append({"role": "user", "content": results})
        else:
            return BlocksmithResult("failed", str(self.saved) if self.saved else None, turns=self.max_turns,
                                    checks=self.checks, usage=usage, error="turn limit reached")
        summary = "\n".join(b.text for b in resp.content if b.type == "text").strip()
        if self.saved is None:
            return BlocksmithResult("failed", None, summary, turn, self.checks,
                                    "the model finished without submitting a block that passes the checks", usage)
        return BlocksmithResult("ok", str(self.saved), summary, turn, self.checks, usage=usage)
