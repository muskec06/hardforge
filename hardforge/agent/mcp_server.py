"""Minimal MCP server (stdio, JSON-RPC 2.0) exposing the AI Architect's design tools (hf_*: library, check,
submit) and the placement tools — a Claude Code / Claude Desktop user designs boards with their own model.

    hardforge mcp            # register in an MCP client as: command "hardforge", args ["mcp"]

Implements initialize, tools/list and tools/call — enough for Claude Code / Claude Desktop.
No dependency on the MCP SDK; messages are newline-delimited JSON on stdin/stdout.
"""
from __future__ import annotations

import json
import sys
import traceback

from pathlib import Path

from hardforge.agent import place_tools

_OUT = {"type": "string", "description": "file to write (default: ./<design name>.design.yaml in the working "
                                         "directory; proposals go to proposed_blocks/ next to it)"}


def _arch_tools() -> list[dict]:
    from hardforge.agent.architect import TOOLS
    out = []
    for t in TOOLS:
        schema = {k: v for k, v in t["input_schema"].items()}
        if t["name"] in ("hf_submit_design", "hf_propose_block"):
            schema = {**schema, "properties": {**schema["properties"], "out": _OUT}}
        out.append({"name": t["name"], "description": t["description"], "inputSchema": schema})
    return out


ARCH_NAMES = {"hf_list_blocks", "hf_block_info", "hf_check_design", "hf_submit_design", "hf_propose_block"}


def _instructions() -> str:
    from hardforge.agent.architect import SYSTEM, _example
    return (SYSTEM.replace("{example}", _example()) + "\n\n--- After a design is submitted, the placement tools "
            "below lay out and route its board. ---\n\n" + place_tools.SYSTEM_PROMPT)


def _arch_call(name: str, args: dict) -> tuple[str, bool]:
    from hardforge.agent.architect import Architect
    from hardforge.core import yamlio
    out = args.pop("out", None)
    if not out:
        try:
            out = f"{yamlio.loads(args.get('yaml', '')).get('name') or 'design'}.design.yaml"
        except Exception:
            out = "design.yaml"
    return Architect(Path(out).resolve(), client=object()).run_tool(name, args)

PROTOCOL = "2025-06-18"


def handle(msg: dict) -> dict | None:
    mid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
    if mid is None:                       # notification (e.g. notifications/initialized)
        return None
    try:
        if method == "initialize":
            result = {"protocolVersion": params.get("protocolVersion", PROTOCOL),
                      "capabilities": {"tools": {}},
                      "serverInfo": {"name": "hardforge", "version": "0.1"},
                      "instructions": _instructions()}
        elif method == "tools/list":
            result = {"tools": _arch_tools() + [{"name": t["name"], "description": t["description"],
                                                 "inputSchema": t["input_schema"]} for t in place_tools.TOOLS]}
        elif method == "tools/call" and params.get("name") in ARCH_NAMES:
            text, err = _arch_call(params["name"], dict(params.get("arguments") or {}))
            result = {"content": [{"type": "text", "text": text}], "isError": err}
        elif method == "tools/call":
            out = place_tools.call(params["name"], params.get("arguments") or {})
            result = {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}],
                      "isError": "error" in out}
        elif method == "ping":
            result = {}
        else:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"unknown method {method}"}}
    except Exception as e:                # report tool failures to the client instead of dying
        return {"jsonrpc": "2.0", "id": mid,
                "result": {"content": [{"type": "text", "text": f"{type(e).__name__}: {e}\n{traceback.format_exc(limit=3)}"}],
                           "isError": True}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def serve(stdin=sys.stdin, stdout=sys.stdout) -> int:
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            stdout.write(json.dumps({"jsonrpc": "2.0", "id": None,
                                     "error": {"code": -32700, "message": "parse error"}}) + "\n")
            stdout.flush()
            continue
        resp = handle(msg)
        if resp is not None:
            stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            stdout.flush()
    return 0
