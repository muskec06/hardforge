"""Model providers for the AI Architect and the Block Smith.

The agents are written against the Anthropic Messages API (`client.beta.messages.create`, content blocks,
`tool_use` / `tool_result`). `client_for(model)` returns that client for Claude models and, for Kimi models
(Moonshot AI), a small adapter with the same surface over Kimi's OpenAI-compatible chat API, so the agent loops
run unchanged. A model id with a slash (`google/gemini-4-hydrogen`, `moonshotai/kimi-k3`, ...) goes through
OpenRouter's OpenAI-compatible API the same way. Credentials: ANTHROPIC_API_KEY (or an `ant auth login` profile)
for Claude; KIMI_API_KEY or MOONSHOT_API_KEY for Kimi, base URL KIMI_BASE_URL (default https://api.moonshot.ai/v1);
OPENROUTER_API_KEY for OpenRouter, base URL OPENROUTER_BASE_URL (default https://openrouter.ai/api/v1).

`PRICES` turns an eval's token usage into dollars. List prices per million tokens, checked 2026-12-01
(Claude: Anthropic model table; Kimi K3: secondary sources, the official table could not be read; OpenRouter
models: the OpenRouter /models endpoint).
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from types import SimpleNamespace
from typing import Any, Optional

# model -> (input, output, cache read) $ per 1M tokens
PRICES: dict[str, tuple[float, float, float]] = {
    "claude-opus-5-5": (4.0, 20.0, 0.20),
    "claude-sonnet-5-5": (2.0, 10.0, 0.10),
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
    "anthropic/claude-haiku-5.5": (0.10, 0.50, 0.01),
    "z-ai/glm-5.3-flash": (0.04, 0.08, 0.03),
    "claude-fable-5-2": (8.0, 40.0, 0.20),
    "kimi-k3": (3.0, 15.0, 0.30),
    "google/gemini-4-hydrogen": (1.5, 7.5, 0.15),
    "google/gemini-4-argon": (2.0, 10.0, 0.20),
    "anthropic/claude-sonnet-5.5": (2.0, 10.0, 0.10),
    "anthropic/claude-opus-5.5": (4.0, 20.0, 0.20),
}


# Studio / web service models (2026-12-01 eval, 17 cases × 2: Haiku 5.5 0.996 at ~$0.01 per design, GLM 5.3 Flash
# 0.993 at ~$0.007; Sonnet 5.5 1.000 at ~$0.11). Override with HARDFORGE_MODEL / HARDFORGE_FALLBACK_MODEL.
SERVICE_MODEL = "anthropic/claude-haiku-5.5"
SERVICE_FALLBACK = "z-ai/glm-5.3-flash"


def service_models() -> list[str]:
    """[primary, fallback] for natural-language jobs; an empty fallback variable disables the fallback."""
    primary = os.environ.get("HARDFORGE_MODEL") or SERVICE_MODEL
    fallback = os.environ.get("HARDFORGE_FALLBACK_MODEL", SERVICE_FALLBACK)
    return [primary] + ([fallback] if fallback and fallback != primary else [])


def has_credentials(model: str) -> bool:
    """Is a key for this model's provider configured on the server?"""
    env = os.environ
    if is_openrouter(model):
        return bool(env.get("OPENROUTER_API_KEY"))
    if is_kimi(model):
        return bool(env.get("KIMI_API_KEY") or env.get("MOONSHOT_API_KEY"))
    try:
        import anthropic  # noqa: F401
    except ImportError:
        return False
    return bool(env.get("ANTHROPIC_API_KEY") or env.get("ANTHROPIC_AUTH_TOKEN"))


def is_kimi(model: str) -> bool:
    return model.startswith("kimi")


def is_openrouter(model: str) -> bool:
    return "/" in model


def cost_usd(model: str, usage: dict) -> Optional[float]:
    """Dollars for one run's usage dict (input_tokens counts uncached input only, as the Anthropic API reports).
    The provider's own billed amount (`billed_usd`, OpenRouter) wins over the list-price estimate."""
    if usage.get("billed_usd"):
        return round(usage["billed_usd"], 4)
    p = PRICES.get(model)
    if p is None:
        return None
    return round((usage.get("input_tokens", 0) * p[0] + usage.get("output_tokens", 0) * p[1]
                  + usage.get("cache_read_input_tokens", 0) * p[2]) / 1e6, 4)


def client_for(model: str):
    if is_openrouter(model):
        return OpenRouterClient()
    if is_kimi(model):
        return KimiClient()
    import anthropic
    return anthropic.Anthropic()


# ---------------------------------------------------------------- OpenAI-compatible chat APIs (Kimi, OpenRouter)
_STOP = {"tool_calls": "tool_use", "stop": "end_turn", "length": "max_tokens", "content_filter": "refusal"}


def _get(obj: Any, key: str, default=None):
    return obj.get(key, default) if isinstance(obj, dict) else getattr(obj, key, default)


def _text_of(content) -> str:
    if isinstance(content, str):
        return content
    return "\n".join(_get(b, "text", "") for b in content or [] if _get(b, "type") == "text")


def to_openai(system, tools, messages) -> tuple[list[dict], list[dict]]:
    """Anthropic-style system/tools/messages -> OpenAI chat `messages` and `tools`."""
    out: list[dict] = []
    sys_text = system if isinstance(system, str) else _text_of(system or [])
    if sys_text:
        out.append({"role": "system", "content": sys_text})
    for m in messages:
        role, content = m["role"], m["content"]
        if role == "assistant":
            msg: dict = {"role": "assistant", "content": _text_of(content) or None}
            blocks = content if isinstance(content, list) else []
            calls = [b for b in blocks if _get(b, "type") == "tool_use"]
            if calls:
                msg["tool_calls"] = [{"id": _get(c, "id"), "type": "function",
                                      "function": {"name": _get(c, "name"),
                                                   "arguments": json.dumps(_get(c, "input") or {})}}
                                     for c in calls]
            thinking = [b for b in blocks if _get(b, "type") == "thinking"]
            reasoning = "".join(_get(b, "thinking", "") for b in thinking)
            if reasoning:
                msg["reasoning_content"] = reasoning        # thinking models expect their reasoning back
            details = [d for b in thinking for d in (_get(b, "details") or [])]
            if details:
                msg["reasoning_details"] = details          # OpenRouter: Gemini needs its signed reasoning back
            out.append(msg)
            continue
        if isinstance(content, str):
            out.append({"role": "user", "content": content})
            continue
        text = []
        for b in content:
            if _get(b, "type") == "tool_result":
                out.append({"role": "tool", "tool_call_id": _get(b, "tool_use_id"),
                            "content": _text_of(_get(b, "content", ""))})
            elif _get(b, "type") == "text":
                text.append(_get(b, "text", ""))
        if text:
            out.append({"role": "user", "content": "\n".join(text)})
    otools = [{"type": "function", "function": {"name": t["name"], "description": t.get("description", ""),
                                                "parameters": t["input_schema"]}} for t in tools or []]
    return out, otools


def from_openai(data: dict) -> SimpleNamespace:
    """OpenAI chat completion -> an object shaped like an Anthropic Message."""
    ch = data["choices"][0]
    msg = ch.get("message") or {}
    blocks = []
    reasoning = msg.get("reasoning_content") or msg.get("reasoning")
    if reasoning or msg.get("reasoning_details"):
        blocks.append(SimpleNamespace(type="thinking", thinking=reasoning or "",
                                      details=msg.get("reasoning_details")))
    if msg.get("content"):
        blocks.append(SimpleNamespace(type="text", text=msg["content"]))
    for c in msg.get("tool_calls") or []:
        fn = c.get("function") or {}
        try:
            args = json.loads(fn.get("arguments") or "{}")
        except json.JSONDecodeError:
            args = {"_invalid_json": fn.get("arguments")}
        blocks.append(SimpleNamespace(type="tool_use", id=c.get("id"), name=fn.get("name"), input=args))
    u = data.get("usage") or {}
    cached = u.get("cached_tokens") or (u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
    usage = SimpleNamespace(input_tokens=max(0, (u.get("prompt_tokens") or 0) - cached),
                            output_tokens=u.get("completion_tokens") or 0, cache_read_input_tokens=cached,
                            billed_usd=u.get("cost") or 0)    # OpenRouter reports the charged amount
    stop = "tool_use" if msg.get("tool_calls") else _STOP.get(ch.get("finish_reason"), "end_turn")
    return SimpleNamespace(content=blocks, stop_reason=stop, stop_details=None, usage=usage,
                           model=data.get("model"))


class ChatClient:
    """`client.beta.messages.create(...)` over an OpenAI-compatible chat completions endpoint."""
    KEY_ENV: tuple[str, ...] = ()
    URL_ENV, DEFAULT_URL = "", ""
    RETRIES, BACKOFF = 4, 2.0

    def __init__(self, api_key: Optional[str] = None, base_url: Optional[str] = None, timeout: float = 600.0):
        self.api_key = api_key or next((os.environ[k] for k in self.KEY_ENV if os.environ.get(k)), None)
        self.base_url = (base_url or os.environ.get(self.URL_ENV) or self.DEFAULT_URL).rstrip("/")
        self.timeout = timeout
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))
        self.messages = self.beta.messages

    def _post(self, body: dict) -> dict:
        if not self.api_key:
            raise RuntimeError(f"no API key: set {' or '.join(self.KEY_ENV)}")
        req = urllib.request.Request(f"{self.base_url}/chat/completions", data=json.dumps(body).encode(),
                                     headers={"Authorization": f"Bearer {self.api_key}",
                                              "Content-Type": "application/json"})
        for attempt in range(self.RETRIES + 1):
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    return json.loads(r.read())
            except urllib.error.HTTPError as e:
                if e.code not in (408, 429, 500, 502, 503, 504) or attempt == self.RETRIES:
                    raise
            except (urllib.error.URLError, ConnectionError, TimeoutError):
                if attempt == self.RETRIES:
                    raise
            time.sleep(self.BACKOFF * 2 ** attempt)     # transient: connection reset, rate limit, 5xx

    def body(self, model: str, max_tokens: int, msgs: list, otools: list, extra: dict) -> dict:
        body: dict = {"model": model, "max_tokens": max_tokens, "messages": msgs}
        if otools:
            body["tools"] = otools
        return body

    def create(self, *, model: str, max_tokens: int, messages: list, system=None, tools=None, **extra):
        """Anthropic-only fields (thinking, betas, fallbacks) are ignored; subclasses may map output_config."""
        msgs, otools = to_openai(system, tools, messages)
        return from_openai(self._post(self.body(model, max_tokens, msgs, otools, extra)))


class KimiClient(ChatClient):
    KEY_ENV = ("KIMI_API_KEY", "MOONSHOT_API_KEY")
    URL_ENV, DEFAULT_URL = "KIMI_BASE_URL", "https://api.moonshot.ai/v1"


class OpenRouterClient(ChatClient):
    KEY_ENV = ("OPENROUTER_API_KEY",)
    URL_ENV, DEFAULT_URL = "OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"

    def body(self, model, max_tokens, msgs, otools, extra):
        body = super().body(model, max_tokens, msgs, otools, extra)
        if model.startswith("anthropic/") and msgs and msgs[0]["role"] == "system":
            # Claude caches only marked prefixes: mark the system prompt (tools sit before it in the prefix)
            msgs[0] = {"role": "system", "content": [{"type": "text", "text": msgs[0]["content"],
                                                      "cache_control": {"type": "ephemeral"}}]}
            last = msgs[-1]                          # moving breakpoint: the whole history so far
            if last["role"] in ("user", "tool") and isinstance(last.get("content"), str) and last["content"]:
                msgs[-1] = {**last, "content": [{"type": "text", "text": last["content"],
                                                 "cache_control": {"type": "ephemeral"}}]}
        effort = (extra.get("output_config") or {}).get("effort")
        if effort:                                   # the agents' effort -> OpenRouter's unified reasoning setting
            body["reasoning"] = {"effort": effort if effort in ("low", "medium", "high") else "high"}
        return body
