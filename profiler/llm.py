"""Thin, provider-agnostic tool-calling layer (Gemini and Claude) with a reply cache.

Every request body is hashed; the reply is stored under data/cache/llm/. In "replay" mode the
cache is the only source, so results reproduce exactly without an API key.
"""
import hashlib
import json
import os
import time

import requests

from . import config


class LLMError(RuntimeError):
    pass


def _cache_path(provider, body):
    """Replies are cached by request. LLM_REPEAT (e.g. '2') starts an independent repeat of the same run, used by
    the robustness test: same prompts, fresh replies, each repeat still replayable."""
    salt = os.environ.get("LLM_REPEAT", "")
    key = hashlib.sha256(json.dumps([provider, body] + ([salt] if salt else []), sort_keys=True,
                                    default=str).encode()).hexdigest()[:24]
    return config.CACHE / "llm" / provider / f"{key}.json"


def _post_cached(provider, url, headers, body, retries=5):
    path = _cache_path(provider, body)
    if path.exists():
        return json.loads(path.read_text()), True
    if config.LLM_MODE == "replay":
        raise LLMError(f"Replay mode: no cached reply ({path.name})")
    for attempt in range(retries):
        try:
            r = requests.post(url, headers=headers, json=body, timeout=600)
        except (requests.ConnectionError, requests.Timeout) as e:      # dropped connections on long generations
            print(f"{provider}: {type(e).__name__}, retrying", flush=True)
            time.sleep(min(60, 5 * 2 ** attempt))
            continue
        if r.status_code == 429 and "per day" in r.text:
            raise LLMError(f"{provider}: daily quota exhausted ({r.text[:300]})")
        if r.status_code in (429, 500, 502, 503, 529):
            time.sleep(min(60, 5 * 2 ** attempt))
            continue
        if r.status_code >= 400:
            raise LLMError(f"{provider} HTTP {r.status_code}: {r.text[:500]}")
        data = r.json()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))
        return data, False
    raise LLMError(f"{provider}: too many retries")


class ToolCall:
    def __init__(self, id, name, args):
        self.id, self.name, self.args = id, name, args or {}


def _gemini_decl(t):
    d = {"name": t["name"], "description": t["description"]}
    if t["parameters"].get("properties"):        # Gemini rejects OBJECT schemas with no properties
        d["parameters"] = t["parameters"]
    return d


class GeminiSession:
    provider = "gemini"

    def __init__(self, system, user, tools, model=None):
        self.model = model or config.GEMINI_MODEL
        self.body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "tools": [{"functionDeclarations": [_gemini_decl(t) for t in tools]}],
            "generationConfig": {"temperature": config.TEMPERATURE},
        }
        self.usage = {"input_tokens": 0, "output_tokens": 0, "calls": 0, "cached_calls": 0}

    def step(self):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        headers = {"Content-Type": "application/json"}
        key = os.environ.get("GEMINI_API_KEY")
        if key:
            headers["x-goog-api-key"] = key
        data, cached = _post_cached("gemini", url, headers, self.body)
        self.usage["calls"] += 1
        self.usage["cached_calls"] += int(cached)
        um = data.get("usageMetadata", {})
        self.usage["input_tokens"] += um.get("promptTokenCount", 0)
        self.usage["output_tokens"] += um.get("candidatesTokenCount", 0)
        cands = data.get("candidates") or []
        if not cands or "content" not in cands[0]:
            raise LLMError(f"Gemini returned no content: {json.dumps(data)[:400]}")
        content = cands[0]["content"]
        self.body["contents"].append(content)          # keep parts as-is (incl. thought signatures)
        text, calls = [], []
        for i, p in enumerate(content.get("parts", [])):
            if "text" in p and not p.get("thought"):
                text.append(p["text"])
            if "functionCall" in p:
                fc = p["functionCall"]
                calls.append(ToolCall(fc.get("id", f"call_{len(self.body['contents'])}_{i}"), fc["name"], fc.get("args")))
        return "\n".join(text), calls

    def add_results(self, results):
        parts = []
        for call, result in results:
            fr = {"name": call.name, "response": {"result": result}}
            if call.id and not call.id.startswith("call_"):
                fr["id"] = call.id
            parts.append({"functionResponse": fr})
        self.body["contents"].append({"role": "user", "parts": parts})

    def add_user(self, text):
        self.body["contents"].append({"role": "user", "parts": [{"text": text}]})


class AnthropicSession:
    provider = "anthropic"

    def __init__(self, system, user, tools, model=None):
        self.model = model or config.ANTHROPIC_MODEL
        self.body = {
            "model": self.model, "max_tokens": 16000,   # temperature is deprecated on Claude 5.x models
            "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            "tools": [{"name": t["name"], "description": t["description"], "input_schema": t["parameters"]}
                      for t in tools],
            "messages": [{"role": "user", "content": user}],
        }
        self.usage = {"input_tokens": 0, "output_tokens": 0, "calls": 0, "cached_calls": 0}

    def step(self):
        headers = {"content-type": "application/json", "anthropic-version": "2023-06-01"}
        key = os.environ.get("ANTHROPIC_API_KEY")
        if key:
            headers["x-api-key"] = key
        self._move_cache_breakpoint()
        data, cached = _post_cached("anthropic", "https://api.anthropic.com/v1/messages", headers, self.body)
        self.usage["calls"] += 1
        self.usage["cached_calls"] += int(cached)
        u = data.get("usage", {})
        self.usage["input_tokens"] += (u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0)
                                       + u.get("cache_creation_input_tokens", 0))
        self.usage["cache_read_tokens"] = self.usage.get("cache_read_tokens", 0) + u.get("cache_read_input_tokens", 0)
        self.usage["output_tokens"] += u.get("output_tokens", 0)
        content = data.get("content", [])
        self.body["messages"].append({"role": "assistant", "content": content})
        text = [b["text"] for b in content if b.get("type") == "text"]
        calls = [ToolCall(b["id"], b["name"], b.get("input")) for b in content if b.get("type") == "tool_use"]
        return "\n".join(text), calls

    def _move_cache_breakpoint(self):
        """Prompt caching: keep one breakpoint on the newest message so each turn re-reads the
        growing conversation (dossier + tool results) from cache instead of paying full input price."""
        for m in self.body["messages"]:
            if isinstance(m["content"], list):
                for b in m["content"]:
                    b.pop("cache_control", None)
        last = self.body["messages"][-1]
        if isinstance(last["content"], str):
            last["content"] = [{"type": "text", "text": last["content"]}]
        last["content"][-1]["cache_control"] = {"type": "ephemeral"}

    def add_results(self, results):
        self.body["messages"].append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": c.id, "content": json.dumps(r, default=str)} for c, r in results]})

    def add_user(self, text):
        self.body["messages"].append({"role": "user", "content": text})


class OpenAICompatSession:
    """OpenAI-compatible chat/completions with tools: DeepSeek and Mistral (and others) use this format."""
    ENDPOINTS = {
        "deepseek": ("https://api.deepseek.com/chat/completions", "DEEPSEEK_API_KEY", "deepseek-flash"),
        "mistral": ("https://api.mistral.ai/v1/chat/completions", "MISTRAL_API_KEY", "mistral-medium-latest"),
    }

    def __init__(self, provider, system, user, tools, model=None):
        self.provider = provider
        self.url, self.key_env, default = self.ENDPOINTS[provider]
        self.model = model or os.environ.get(f"{provider.upper()}_MODEL", default)
        self.body = {
            "model": self.model, "temperature": config.TEMPERATURE,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "tools": [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                        "parameters": t["parameters"]}} for t in tools],
        }
        self.usage = {"input_tokens": 0, "output_tokens": 0, "calls": 0, "cached_calls": 0}

    def step(self):
        headers = {"Content-Type": "application/json"}
        if os.environ.get(self.key_env):
            headers["Authorization"] = f"Bearer {os.environ[self.key_env]}"
        data, cached = _post_cached(self.provider, self.url, headers, self.body)
        self.usage["calls"] += 1
        self.usage["cached_calls"] += int(cached)
        u = data.get("usage", {})
        self.usage["input_tokens"] += u.get("prompt_tokens", 0)
        self.usage["output_tokens"] += u.get("completion_tokens", 0)
        self.usage["cache_read_tokens"] = (self.usage.get("cache_read_tokens", 0) + (u.get("prompt_cache_hit_tokens")
                                           or (u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0))
        msg = data["choices"][0]["message"]
        keep = {k: v for k, v in msg.items() if k in ("role", "content", "tool_calls")}
        keep["content"] = keep.get("content") or ""
        self.body["messages"].append(keep)
        calls = []
        for tc in msg.get("tool_calls") or []:
            try:
                args = json.loads(tc["function"].get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            calls.append(ToolCall(tc["id"], tc["function"]["name"], args))
        return msg.get("content") or "", calls

    def add_results(self, results):
        for c, r in results:
            self.body["messages"].append({"role": "tool", "tool_call_id": c.id, "name": c.name,
                                          "content": json.dumps(r, default=str)})

    def add_user(self, text):
        self.body["messages"].append({"role": "user", "content": text})


class OpenAIResponsesSession:
    """OpenAI Responses API: needed because reasoning models reject function tools on chat/completions.
    Conversation state is chained with previous_response_id; instructions are re-sent on every turn."""
    URL = "https://api.openai.com/v1/responses"

    def __init__(self, system, user, tools, model=None):
        self.provider = "openai"
        self.model = model or os.environ.get("OPENAI_MODEL", "gpt-6.2-sol")
        self.instructions = system
        self.tools = [{"type": "function", "name": t["name"], "description": t["description"],
                       "parameters": t["parameters"]} for t in tools]
        self.pending = [{"role": "user", "content": user}]
        self.prev = None
        self.usage = {"input_tokens": 0, "output_tokens": 0, "calls": 0, "cached_calls": 0}

    def step(self):
        body = {"model": self.model, "instructions": self.instructions, "input": self.pending, "tools": self.tools}
        if self.prev:
            body["previous_response_id"] = self.prev
        headers = {"Content-Type": "application/json", "Authorization": f"Bearer {os.environ.get('OPENAI_API_KEY', '')}"}
        data, cached = _post_cached("openai", self.URL, headers, body)
        self.usage["calls"] += 1
        self.usage["cached_calls"] += int(cached)
        u = data.get("usage", {})
        self.usage["input_tokens"] += u.get("input_tokens", 0)
        self.usage["output_tokens"] += u.get("output_tokens", 0)
        self.usage["cache_read_tokens"] = (self.usage.get("cache_read_tokens", 0)
                                           + (u.get("input_tokens_details") or {}).get("cached_tokens", 0))
        self.prev, self.pending = data["id"], []
        text, calls = "", []
        for item in data.get("output", []):
            if item.get("type") == "function_call":
                try:
                    args = json.loads(item.get("arguments") or "{}")
                except json.JSONDecodeError:
                    args = {}
                calls.append(ToolCall(item["call_id"], item["name"], args))
            elif item.get("type") == "message":
                text += "".join(c.get("text", "") for c in item.get("content", []) if c.get("type") == "output_text")
        return text, calls

    def add_results(self, results):
        for c, r in results:
            self.pending.append({"type": "function_call_output", "call_id": c.id, "output": json.dumps(r, default=str)})

    def add_user(self, text):
        self.pending.append({"role": "user", "content": text})


class ScriptedSession:
    """Deterministic stand-in used in tests: replays a list of tool calls."""
    provider = "scripted"

    def __init__(self, script):
        self.script = list(script)
        self.usage = {"input_tokens": 0, "output_tokens": 0, "calls": 0, "cached_calls": 0}
        self.results = []

    def step(self):
        self.usage["calls"] += 1
        if not self.script:
            return "done", []
        name, args = self.script.pop(0)
        return "", [ToolCall(f"s{self.usage['calls']}", name, args)]

    def add_results(self, results):
        self.results.extend(results)

    def add_user(self, text):
        pass


def new_session(system, user, tools, provider=None, model=None):
    provider = provider or config.LLM_PROVIDER
    if provider == "gemini":
        return GeminiSession(system, user, tools, model)
    if provider == "anthropic":
        return AnthropicSession(system, user, tools, model)
    if provider == "openai":
        return OpenAIResponsesSession(system, user, tools, model)
    if provider in OpenAICompatSession.ENDPOINTS:
        return OpenAICompatSession(provider, system, user, tools, model)
    raise ValueError(provider)
