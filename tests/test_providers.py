"""Kimi adapter: Anthropic-shaped agent loops over an OpenAI-compatible chat API (no network)."""
import json
from pathlib import Path

from hardforge.agent.architect import Architect
from hardforge.agent.providers import KimiClient, client_for, cost_usd, from_openai, to_openai

DESIGN = Path("examples/thermostat/design/thermostat.design.yaml").read_text()


def test_round_trip_of_tool_calls_and_results():
    system = [{"type": "text", "text": "You design boards."}]
    tools = [{"name": "hf_submit_design", "description": "submit", "strict": True,
              "input_schema": {"type": "object", "properties": {"yaml": {"type": "string"}}}}]
    resp = from_openai({"choices": [{"finish_reason": "tool_calls", "message": {
        "content": "Submitting.", "reasoning_content": "plan",
        "tool_calls": [{"id": "c1", "type": "function",
                        "function": {"name": "hf_submit_design", "arguments": json.dumps({"yaml": "x"})}}]}}],
        "usage": {"prompt_tokens": 1000, "completion_tokens": 50, "prompt_tokens_details": {"cached_tokens": 800}}})
    assert resp.stop_reason == "tool_use" and [b.type for b in resp.content] == ["thinking", "text", "tool_use"]
    assert resp.content[2].input == {"yaml": "x"}
    assert (resp.usage.input_tokens, resp.usage.cache_read_input_tokens, resp.usage.output_tokens) == (200, 800, 50)
    msgs = [{"role": "user", "content": "make a board"}, {"role": "assistant", "content": resp.content},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "c1", "content": "ok"}]}]
    out, otools = to_openai(system, tools, msgs)
    assert [m["role"] for m in out] == ["system", "user", "assistant", "tool"]
    assert out[2]["tool_calls"][0]["function"]["name"] == "hf_submit_design" and out[2]["reasoning_content"] == "plan"
    assert out[3] == {"role": "tool", "tool_call_id": "c1", "content": "ok"}
    assert otools[0]["function"]["parameters"]["type"] == "object" and "strict" not in otools[0]["function"]


def test_architect_runs_on_kimi_adapter(tmp_path):
    """The unchanged agent loop: one tool call that submits a compiling design, then a closing text turn."""
    replies = iter([
        {"choices": [{"finish_reason": "tool_calls", "message": {"content": None, "tool_calls": [
            {"id": "c1", "type": "function",
             "function": {"name": "hf_submit_design", "arguments": json.dumps({"yaml": DESIGN})}}]}}],
         "usage": {"prompt_tokens": 5000, "completion_tokens": 900}},
        {"choices": [{"finish_reason": "stop", "message": {"content": "Done: thermostat."}}],
         "usage": {"prompt_tokens": 6000, "completion_tokens": 20}},
    ])
    sent = []
    client = KimiClient(api_key="test")
    client._post = lambda body: (sent.append(body), next(replies))[1]
    res = Architect(tmp_path / "t.design.yaml", client=client, model="kimi-k3").run("a thermostat")
    assert res.status == "ok" and res.turns == 2 and Path(res.design_path).exists(), res.error
    assert sent[1]["messages"][-1]["role"] == "tool" and "thinking" not in sent[0]
    assert res.usage["output_tokens"] == 920
    assert cost_usd("kimi-k3", res.usage) == round((11000 * 3 + 920 * 15) / 1e6, 4)


def test_client_choice_by_model():
    assert isinstance(client_for("kimi-k3"), KimiClient)
    assert cost_usd("claude-sonnet-5-5", {"input_tokens": 10 ** 6, "output_tokens": 10 ** 5}) == 3.0
    assert cost_usd("some-model", {}) is None
