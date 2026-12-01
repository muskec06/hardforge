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


def test_openrouter_model_and_reasoning_details_round_trip():
    from hardforge.agent.providers import OpenRouterClient
    assert isinstance(client_for("google/gemini-4-hydrogen"), OpenRouterClient)
    details = [{"type": "reasoning.encrypted", "data": "sig", "format": "google-gemini-v1", "index": 0}]
    resp = from_openai({"choices": [{"finish_reason": "tool_calls", "message": {
        "content": None, "reasoning": "think", "reasoning_details": details,
        "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "t", "arguments": "{}"}}]}}]})
    assert resp.content[0].thinking == "think" and resp.content[0].details == details
    out, _ = to_openai(None, [], [{"role": "user", "content": "x"}, {"role": "assistant", "content": resp.content}])
    assert out[1]["reasoning_details"] == details and out[1]["reasoning_content"] == "think"
    assert cost_usd("google/gemini-4-hydrogen", {"input_tokens": 10 ** 6, "output_tokens": 10 ** 5}) == 2.25


def test_openrouter_forwards_effort_as_reasoning():
    from hardforge.agent.providers import OpenRouterClient
    c = OpenRouterClient(api_key="test")
    sent = []
    c._post = lambda body: (sent.append(body), {"choices": [{"finish_reason": "stop", "message": {"content": "hi"}}]})[1]
    c.beta.messages.create(model="anthropic/claude-sonnet-5.5", max_tokens=10, messages=[{"role": "user", "content": "x"}],
                           thinking={"type": "adaptive"}, output_config={"effort": "max"})
    assert sent[0]["reasoning"] == {"effort": "high"} and "thinking" not in sent[0]


def test_chat_client_retries_transient_errors(monkeypatch):
    import io
    from hardforge.agent import providers
    calls = []

    def fake_urlopen(req, timeout):
        calls.append(1)
        if len(calls) < 3:
            raise ConnectionResetError(104, "reset")
        return io.BytesIO(json.dumps({"ok": 1}).encode())
    monkeypatch.setattr(providers.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(providers.time, "sleep", lambda s: None)
    assert providers.OpenRouterClient(api_key="t")._post({}) == {"ok": 1} and len(calls) == 3


def test_service_falls_back_when_the_primary_model_fails(monkeypatch, tmp_path):
    from hardforge.agent import architect as A
    monkeypatch.setenv("OPENROUTER_API_KEY", "x")
    monkeypatch.setenv("HARDFORGE_MODEL", "vendor/primary")
    monkeypatch.setenv("HARDFORGE_FALLBACK_MODEL", "vendor/fallback")
    outcome = {}

    class Fake:
        def __init__(self, out, model, **kw):
            self.model = model

        def run(self, request, base=None):
            o = outcome[self.model]
            if isinstance(o, Exception):
                raise o
            return o
    monkeypatch.setattr(A, "Architect", Fake)
    outcome.update({"vendor/primary": RuntimeError("503"), "vendor/fallback": A.ArchitectResult("ok")})
    res, model = A.run_service(tmp_path / "d.yaml", "a board")
    assert res.status == "ok" and model == "vendor/fallback"
    # block proposals are a valid answer: no second model
    outcome["vendor/primary"] = A.ArchitectResult("failed", proposals=["p.yaml"])
    assert A.run_service(tmp_path / "d.yaml", "nRF52 tag")[1] == "vendor/primary"
    # no key for the provider: nothing runs
    monkeypatch.delenv("OPENROUTER_API_KEY")
    assert A.run_service(tmp_path / "d.yaml", "x")[0].error.startswith("no model")
    from hardforge.agent.providers import service_models
    monkeypatch.setenv("HARDFORGE_FALLBACK_MODEL", "")
    assert service_models() == ["vendor/primary"]
