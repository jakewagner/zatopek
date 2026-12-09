"""Model providers for the built-in coach.

The coach talks to a model through one small interface, ``Model.complete``. Two adapters
implement it:

- ``ClaudeModel``: Anthropic's API through the official ``anthropic`` SDK.
- ``OpenAICompatibleModel``: any server that speaks the OpenAI Chat Completions format
  (OpenAI, OpenRouter, Gemini, Mistral, Groq, Ollama, LM Studio and others).

Conversation history is kept in a neutral, JSON-friendly shape so it can be stored and replayed:

    {"role": "user", "content": "..."}
    {"role": "assistant", "text": "...", "tool_calls": [{"id", "name", "arguments"}],
     "provider": "claude", "raw": [...]}
    {"role": "tool", "id": "...", "name": "...", "content": "...", "is_error": False}

``raw`` is the provider's own copy of an assistant turn. It is replayed unchanged to the same
provider (Claude needs its thinking blocks back as it sent them) and ignored by any other.
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

from ..config import Config

DEFAULT_CLAUDE_MODEL = "claude-opus-5-5"
DEFAULT_CLAUDE_EFFORT = "medium"
MAX_TOKENS = 16000
OPENAI_BASE_URL = "https://api.openai.com/v1"

# Claude models that take the server-side refusal fallback (beta). On these, a request declined
# by a safety classifier is re-run on the model Anthropic recommends, inside the same call.
FALLBACK_BETA = "server-side-fallback-2026-07-01"
FALLBACK_MODELS = {"claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5"}


class ModelError(RuntimeError):
    """The model could not be reached or rejected the request. The message is safe to show."""


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict  # JSON Schema for the arguments


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict | None  # None when the model sent arguments that were not valid JSON
    error: str = ""


@dataclass
class Reply:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    stop: str = "end"  # "end", "tools", "length" (cut off) or "refusal"
    raw: Any = None
    provider: str = ""

    def as_history(self) -> dict:
        return {"role": "assistant", "text": self.text, "provider": self.provider, "raw": self.raw,
                "tool_calls": [{"id": c.id, "name": c.name, "arguments": c.arguments or {}} for c in self.tool_calls]}


class Model(Protocol):
    provider: str
    name: str

    def complete(self, system: str, history: list[dict], tools: list[ToolSpec]) -> Reply: ...


# ---------- Claude ----------
class ClaudeModel:
    provider = "claude"

    def __init__(self, model: str = DEFAULT_CLAUDE_MODEL, effort: str | None = None, client=None):
        self.name = model
        # Opus 5.5 defaults to medium effort; say so explicitly. Other models keep their own default.
        self.effort = effort or (DEFAULT_CLAUDE_EFFORT if model == DEFAULT_CLAUDE_MODEL else None)
        if client is None:
            try:
                import anthropic
            except ImportError as e:  # pragma: no cover - it is a declared dependency
                raise ModelError("The `anthropic` package is missing. Reinstall zatopek.") from e
            # Credentials come from the environment: ANTHROPIC_API_KEY, or an `ant auth login` profile.
            client = anthropic.Anthropic()
        self.client = client

    def complete(self, system: str, history: list[dict], tools: list[ToolSpec]) -> Reply:
        import anthropic

        request: dict[str, Any] = {
            "model": self.name,
            "max_tokens": MAX_TOKENS,
            "system": system,
            "messages": self._messages(history),
            "tools": [{"name": t.name, "description": t.description, "input_schema": t.parameters} for t in tools],
            "cache_control": {"type": "ephemeral"},  # cache the stable prefix between turns
        }
        if self.effort:
            request["output_config"] = {"effort": self.effort}
        try:
            if self.name in FALLBACK_MODELS:
                response = self.client.beta.messages.create(betas=[FALLBACK_BETA], fallbacks="default", **request)
            else:
                response = self.client.messages.create(**request)
        except anthropic.AuthenticationError as e:
            raise ModelError("Claude rejected the credentials. Run `ant auth login` or set ANTHROPIC_API_KEY.") from e
        except anthropic.PermissionDeniedError as e:
            raise ModelError(f"This Claude credential isn't allowed to do that: {e.message}") from e
        except anthropic.NotFoundError as e:
            raise ModelError(f"Claude doesn't know the model {self.name!r}. Check ZATOPEK_MODEL.") from e
        except anthropic.RateLimitError as e:
            raise ModelError("Claude is rate limiting this account. Try again in a minute.") from e
        except anthropic.APIStatusError as e:
            raise ModelError(f"Claude returned an error ({e.status_code}): {e.message}") from e
        except anthropic.APIConnectionError as e:
            raise ModelError("Couldn't reach Claude. Check the internet connection.") from e
        except TypeError as e:
            if "authentication method" not in str(e):
                raise
            # The SDK found no key and no sign-in when it built the request.
            raise ModelError("No Claude credentials found. Run `ant auth login` or set ANTHROPIC_API_KEY, "
                             "or choose another provider with ZATOPEK_PROVIDER.") from e
        return self._reply(response)

    def _reply(self, response) -> Reply:
        # Check why it stopped before reading the content: a refusal has nothing usable in it.
        if response.stop_reason == "refusal":
            return Reply(stop="refusal", provider=self.provider)
        text = "".join(block.text for block in response.content if block.type == "text")
        if response.stop_reason == "max_tokens":
            return Reply(text=text, stop="length", provider=self.provider)  # a cut-off tool call must not run
        calls = [ToolCall(block.id, block.name, dict(block.input)) for block in response.content
                 if block.type == "tool_use"]
        raw = response.to_dict()["content"]  # replayed unchanged: thinking and fallback blocks included
        return Reply(text=text, tool_calls=calls, stop="tools" if calls else "end", raw=raw, provider=self.provider)

    def _messages(self, history: list[dict]) -> list[dict]:
        messages: list[dict] = []
        results: list[dict] = []

        def flush() -> None:
            if results:  # every result of one round goes back in a single user message
                messages.append({"role": "user", "content": list(results)})
                results.clear()

        for entry in history:
            if entry["role"] == "tool":
                block = {"type": "tool_result", "tool_use_id": entry["id"], "content": entry["content"]}
                if entry.get("is_error"):
                    block["is_error"] = True
                results.append(block)
                continue
            flush()
            if entry["role"] == "user":
                messages.append({"role": "user", "content": entry["content"]})
            elif entry.get("provider") == self.provider and entry.get("raw"):
                messages.append({"role": "assistant", "content": entry["raw"]})
            else:
                blocks: list[dict] = [{"type": "text", "text": entry["text"]}] if entry.get("text") else []
                blocks += [{"type": "tool_use", "id": c["id"], "name": c["name"], "input": c["arguments"]}
                           for c in entry.get("tool_calls", [])]
                messages.append({"role": "assistant", "content": blocks or [{"type": "text", "text": "(no reply)"}]})
        flush()
        return messages


# ---------- any OpenAI-compatible server ----------
class OpenAICompatibleModel:
    provider = "openai"

    def __init__(self, model: str, base_url: str = OPENAI_BASE_URL, api_key: str | None = None,
                 session=None, timeout: float = 600, retries: int = 2):
        self.name = model
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.api_key = api_key  # optional: local servers such as Ollama don't need one
        self.timeout = timeout
        self.retries = retries
        if session is None:
            import requests

            session = requests.Session()
        self.session = session

    def complete(self, system: str, history: list[dict], tools: list[ToolSpec]) -> Reply:
        body = {
            "model": self.name,
            "messages": [{"role": "system", "content": system}, *self._messages(history)],
            "tools": [{"type": "function", "function": {"name": t.name, "description": t.description,
                                                         "parameters": t.parameters}} for t in tools],
        }
        data = self._post(body)
        try:
            choice = data["choices"][0]
            message = choice["message"]
        except (KeyError, IndexError, TypeError) as e:
            raise ModelError(f"Unexpected reply from {self.url}: {str(data)[:200]}") from e

        calls = []
        for call in message.get("tool_calls") or []:
            fn = call.get("function") or {}
            try:
                args = json.loads(fn.get("arguments") or "{}")
                if not isinstance(args, dict):
                    raise ValueError("arguments must be a JSON object")
                calls.append(ToolCall(call.get("id") or f"call_{len(calls)}", fn.get("name", ""), args))
            except ValueError as e:
                calls.append(ToolCall(call.get("id") or f"call_{len(calls)}", fn.get("name", ""), None, str(e)))
        text = message.get("content") or ""
        finish = choice.get("finish_reason")
        if finish == "content_filter":
            return Reply(stop="refusal", provider=self.provider)
        if finish == "length":
            return Reply(text=text, stop="length", provider=self.provider)
        return Reply(text=text, tool_calls=calls, stop="tools" if calls else "end", provider=self.provider)

    def _post(self, body: dict) -> dict:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        last = ""
        for attempt in range(self.retries + 1):
            try:
                response = self.session.post(self.url, headers=headers, json=body, timeout=self.timeout)
            except Exception as e:  # connection errors differ per HTTP library
                last = f"Couldn't reach {self.url}: {e.__class__.__name__}"
            else:
                if response.status_code == 200:
                    try:
                        return response.json()
                    except ValueError as e:
                        raise ModelError(f"{self.url} did not return JSON") from e
                detail = (response.text or "")[:300]
                if response.status_code in (401, 403):
                    raise ModelError(f"The model server rejected the API key ({response.status_code}). "
                                     "Check ZATOPEK_API_KEY.")
                if response.status_code == 404:
                    raise ModelError(f"Model {self.name!r} or {self.url} was not found (404). "
                                     "Check ZATOPEK_MODEL and ZATOPEK_BASE_URL.")
                last = f"The model server returned {response.status_code}: {detail}"
                if response.status_code != 429 and response.status_code < 500:
                    raise ModelError(last)
            if attempt < self.retries:
                time.sleep(2 ** attempt)
        raise ModelError(last)

    def _messages(self, history: list[dict]) -> list[dict]:
        messages = []
        for entry in history:
            if entry["role"] == "user":
                messages.append({"role": "user", "content": entry["content"]})
            elif entry["role"] == "tool":
                messages.append({"role": "tool", "tool_call_id": entry["id"], "content": entry["content"]})
            else:
                message: dict[str, Any] = {"role": "assistant", "content": entry.get("text") or None}
                if entry.get("tool_calls"):
                    message["tool_calls"] = [
                        {"id": c["id"], "type": "function",
                         "function": {"name": c["name"], "arguments": json.dumps(c["arguments"])}}
                        for c in entry["tool_calls"]]
                elif message["content"] is None:
                    message["content"] = "(no reply)"
                messages.append(message)
        return messages


# ---------- choosing a model ----------
@dataclass(frozen=True)
class Settings:
    provider: str
    model: str
    base_url: str = ""
    effort: str = ""


def settings(cfg: Config, env: dict[str, str] | None = None) -> Settings:
    """Environment variables win over the ``[coach]`` table in zatopek.toml. Keys are env-only."""
    env = os.environ if env is None else env

    def pick(name: str) -> str:
        return (env.get(f"ZATOPEK_{name.upper()}") or cfg.coach.get(name) or "").strip()

    provider = pick("provider").lower() or "claude"
    if provider in ("anthropic",):
        provider = "claude"
    if provider in ("openai-compatible", "openai_compatible", "compatible"):
        provider = "openai"
    if provider not in ("claude", "openai"):
        raise ModelError(f"Unknown provider {provider!r}. Use \"claude\", or \"openai\" for any "
                         "OpenAI-compatible server (OpenAI, OpenRouter, Ollama and others).")
    model = pick("model")
    if provider == "claude":
        return Settings("claude", model or DEFAULT_CLAUDE_MODEL, effort=pick("effort"))
    if not model:
        raise ModelError("Set ZATOPEK_MODEL (or model in [coach]) to the model name your provider uses.")
    return Settings("openai", model, base_url=pick("base_url") or OPENAI_BASE_URL)


def build(cfg: Config, env: dict[str, str] | None = None) -> Model:
    env = os.environ if env is None else env
    chosen = settings(cfg, env)
    if chosen.provider == "claude":
        return ClaudeModel(chosen.model, effort=chosen.effort or None)
    return OpenAICompatibleModel(chosen.model, chosen.base_url,
                                 api_key=env.get("ZATOPEK_API_KEY") or env.get("OPENAI_API_KEY"))
