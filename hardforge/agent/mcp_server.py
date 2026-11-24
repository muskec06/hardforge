"""Minimal MCP server (stdio, JSON-RPC 2.0) exposing the placement tools.

    hardforge mcp            # register in an MCP client as: command "hardforge", args ["mcp"]

Implements initialize, tools/list and tools/call — enough for Claude Code / Claude Desktop.
No dependency on the MCP SDK; messages are newline-delimited JSON on stdin/stdout.
"""
from __future__ import annotations

import json
import sys
import traceback

from hardforge.agent import place_tools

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
                      "instructions": place_tools.SYSTEM_PROMPT}
        elif method == "tools/list":
            result = {"tools": [{"name": t["name"], "description": t["description"],
                                 "inputSchema": t["input_schema"]} for t in place_tools.TOOLS]}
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
