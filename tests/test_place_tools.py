"""AI architect placement tools and the MCP server (no placement run: fast)."""
import io
import json

from hardforge.agent import mcp_server, place_tools as T

BM1 = "examples/bm1_esp32s3_can/design/bm1.design.yaml"


def test_infer_lists_known_rules_roles_and_questions():
    r = T.hf_infer_constraints(BM1)
    assert r["ok"] and r["roles"]["buck.CHF"]["ref"] == "C3"
    assert {x["source"].split(":")[0] for x in r["rules"]} == {"block", "derived"}
    assert any("usb.J" in q for q in r["questions"])          # connector edge is intent, not netlist


def test_validate_returns_fixes():
    r = T.hf_validate(BM1, [{"type": "edge", "part": "usb.J", "side": "left", "rot": 90},
                            {"type": "apart", "parts": ["buck.U", "uart.U"], "dmin": 8},
                            {"type": "near", "part": "mcu.C_HF", "target": {"ref": "mcu.U", "pin": "3V"}, "dmax": 2}])
    assert not r["ok"] and [a["summary"] for a in r["accepted"]] == ["U1 ↔ U3 ≥ 8 mm"]
    codes = {x["code"]: x["fix"] for x in r["rejected"]}
    assert set(codes) == {"LLM_COORDS", "PIN_UNKNOWN"} and "3V3" in codes["PIN_UNKNOWN"]


def test_mcp_initialize_list_call():
    msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
             "params": {"name": "hf_validate", "arguments": {"design": BM1, "rules": [{"type": "teleport"}]}}},
            {"jsonrpc": "2.0", "id": 4, "method": "nope"}]
    out = io.StringIO()
    mcp_server.serve(io.StringIO("\n".join(json.dumps(m) for m in msgs)), out)
    rs = [json.loads(x) for x in out.getvalue().splitlines()]
    assert [r["id"] for r in rs] == [1, 2, 3, 4]               # the notification gets no reply
    assert "Never produce coordinates" in rs[0]["result"]["instructions"]
    assert [t["name"] for t in rs[1]["result"]["tools"]] == ["hf_infer_constraints", "hf_validate", "hf_place", "hf_modify"]
    body = json.loads(rs[2]["result"]["content"][0]["text"])
    assert body["rejected"][0]["code"] == "RULE_TYPE" and rs[3]["error"]["code"] == -32601
    assert json.loads(open("hardforge/agent/place_tools.json").read()) == T.TOOLS
