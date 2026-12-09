import json
from types import SimpleNamespace

import pytest

from zatopek.coach import models
from zatopek.coach.models import ClaudeModel, ModelError, OpenAICompatibleModel, Reply, ToolCall, ToolSpec

TOOLS = [ToolSpec("read_file", "Read a file.", {"type": "object", "properties": {"path": {"type": "string"}},
                                                "required": ["path"], "additionalProperties": False})]
HISTORY = [
    {"role": "user", "content": "[Tue 2027-03-02 07:00] what's my plan?"},
    {"role": "assistant", "text": "Let me look.", "provider": "claude",
     "raw": [{"type": "thinking", "thinking": "", "signature": "sig"},
             {"type": "text", "text": "Let me look."},
             {"type": "tool_use", "id": "t1", "name": "read_file", "input": {"path": "plans/w.md"}},
             {"type": "tool_use", "id": "t2", "name": "read_file", "input": {"path": "nope.md"}}],
     "tool_calls": [{"id": "t1", "name": "read_file", "arguments": {"path": "plans/w.md"}},
                    {"id": "t2", "name": "read_file", "arguments": {"path": "nope.md"}}]},
    {"role": "tool", "id": "t1", "name": "read_file", "content": "# Week", "is_error": False},
    {"role": "tool", "id": "t2", "name": "read_file", "content": "nope.md doesn't exist.", "is_error": True},
    {"role": "assistant", "text": "Easy 8 km today.", "provider": "claude", "tool_calls": [],
     "raw": [{"type": "text", "text": "Easy 8 km today."}]},
    {"role": "user", "content": "[Tue 2027-03-02 07:05] thanks"},
]


# ---------- Claude ----------
def block(**fields):
    return SimpleNamespace(**fields)


class FakeResponse:
    def __init__(self, content, stop_reason="end_turn"):
        self.content, self.stop_reason = content, stop_reason

    def to_dict(self):
        return {"content": [vars(b) for b in self.content]}


class FakeAnthropic:
    def __init__(self, response=None, error=None):
        self.response, self.error, self.calls = response, error, []
        self.messages = SimpleNamespace(create=lambda **kw: self._create("messages", kw))
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: self._create("beta", kw)))

    def _create(self, surface, kwargs):
        self.calls.append((surface, kwargs))
        if self.error:
            raise self.error
        return self.response


def test_claude_request_shape_and_refusal_fallback_on_the_default_model():
    client = FakeAnthropic(FakeResponse([block(type="text", text="hi")]))
    model = ClaudeModel(client=client)
    reply = model.complete("SYSTEM", HISTORY[:1], TOOLS)

    surface, sent = client.calls[0]
    assert surface == "beta"
    assert sent["model"] == "claude-opus-5-5" and sent["max_tokens"] == 16000
    assert sent["betas"] == ["server-side-fallback-2026-07-01"] and sent["fallbacks"] == "default"
    assert sent["output_config"] == {"effort": "medium"}
    assert sent["cache_control"] == {"type": "ephemeral"}
    assert sent["system"] == "SYSTEM"
    assert sent["tools"] == [{"name": "read_file", "description": "Read a file.", "input_schema": TOOLS[0].parameters}]
    assert "thinking" not in sent and "tool_choice" not in sent and "temperature" not in sent
    assert reply.text == "hi" and reply.stop == "end" and reply.provider == "claude"


def test_claude_other_models_skip_the_fallback_and_keep_their_own_effort():
    client = FakeAnthropic(FakeResponse([block(type="text", text="hi")]))
    ClaudeModel("claude-haiku-5-5", client=client).complete("S", HISTORY[:1], TOOLS)
    surface, sent = client.calls[0]
    assert surface == "messages" and "fallbacks" not in sent and "betas" not in sent and "output_config" not in sent
    ClaudeModel("claude-haiku-5-5", effort="low", client=client).complete("S", HISTORY[:1], TOOLS)
    assert client.calls[1][1]["output_config"] == {"effort": "low"}


def test_claude_history_replays_its_own_turns_unchanged_and_groups_tool_results():
    client = FakeAnthropic(FakeResponse([block(type="text", text="ok")]))
    ClaudeModel(client=client).complete("S", HISTORY, TOOLS)
    sent = client.calls[0][1]["messages"]
    assert [m["role"] for m in sent] == ["user", "assistant", "user", "assistant", "user"]
    assert sent[1]["content"] == HISTORY[1]["raw"]  # thinking block included, untouched
    assert sent[2]["content"] == [
        {"type": "tool_result", "tool_use_id": "t1", "content": "# Week"},
        {"type": "tool_result", "tool_use_id": "t2", "content": "nope.md doesn't exist.", "is_error": True},
    ]


def test_claude_rebuilds_turns_that_came_from_another_provider_or_were_trimmed():
    history = [dict(HISTORY[0]), {**HISTORY[1], "raw": None}, HISTORY[2], HISTORY[3],
               {"role": "assistant", "text": "", "tool_calls": [], "provider": "openai", "raw": None}]
    client = FakeAnthropic(FakeResponse([block(type="text", text="ok")]))
    ClaudeModel(client=client).complete("S", history, TOOLS)
    sent = client.calls[0][1]["messages"]
    assert sent[1]["content"] == [
        {"type": "text", "text": "Let me look."},
        {"type": "tool_use", "id": "t1", "name": "read_file", "input": {"path": "plans/w.md"}},
        {"type": "tool_use", "id": "t2", "name": "read_file", "input": {"path": "nope.md"}},
    ]
    assert sent[3]["content"] == [{"type": "text", "text": "(no reply)"}]


def test_claude_tool_calls_refusal_and_cut_off_replies():
    content = [block(type="thinking", thinking="", signature="s"), block(type="text", text="Checking."),
               block(type="tool_use", id="t9", name="read_file", input={"path": "a.md"})]
    reply = ClaudeModel(client=FakeAnthropic(FakeResponse(content, "tool_use"))).complete("S", HISTORY[:1], TOOLS)
    assert reply.stop == "tools" and reply.tool_calls == [ToolCall("t9", "read_file", {"path": "a.md"})]
    assert [b["type"] for b in reply.raw] == ["thinking", "text", "tool_use"]
    assert reply.as_history()["raw"] == reply.raw and reply.as_history()["provider"] == "claude"

    refused = ClaudeModel(client=FakeAnthropic(FakeResponse([], "refusal"))).complete("S", HISTORY[:1], TOOLS)
    assert refused.stop == "refusal" and refused.raw is None

    cut = ClaudeModel(client=FakeAnthropic(FakeResponse(content, "max_tokens"))).complete("S", HISTORY[:1], TOOLS)
    assert cut.stop == "length" and cut.tool_calls == [] and cut.raw is None  # a cut-off call never runs


def test_claude_errors_become_plain_messages():
    import anthropic
    import httpx2

    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")

    def status(cls, code):
        return cls("nope", response=httpx2.Response(code, request=request), body=None)

    cases = [
        (status(anthropic.AuthenticationError, 401), "ant auth login"),
        (status(anthropic.NotFoundError, 404), "doesn't know the model"),
        (status(anthropic.RateLimitError, 429), "rate limiting"),
        (status(anthropic.InternalServerError, 500), r"error \(500\)"),
        (anthropic.APIConnectionError(request=request), "Couldn't reach Claude"),
        (TypeError('"Could not resolve authentication method. Expected one of api_key..."'), "No Claude credentials found"),
    ]
    for error, message in cases:
        with pytest.raises(ModelError, match=message):
            ClaudeModel(client=FakeAnthropic(error=error)).complete("S", HISTORY[:1], TOOLS)


# ---------- OpenAI-compatible ----------
class FakeHTTP:
    def __init__(self, *responses):
        self.responses, self.calls = list(responses), []

    def post(self, url, headers, json, timeout):
        self.calls.append({"url": url, "headers": headers, "json": json})
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        code, body = item
        return SimpleNamespace(status_code=code, text=body if isinstance(body, str) else "",
                               json=lambda: body if not isinstance(body, str) else (_ for _ in ()).throw(ValueError()))


def choice(message, finish="stop"):
    return 200, {"choices": [{"message": message, "finish_reason": finish}]}


def test_openai_request_shape_and_history():
    http = FakeHTTP(choice({"role": "assistant", "content": "hello"}))
    model = OpenAICompatibleModel("some-model", "http://localhost:11434/v1/", api_key="k", session=http)
    reply = model.complete("SYSTEM", HISTORY, TOOLS)

    call = http.calls[0]
    assert call["url"] == "http://localhost:11434/v1/chat/completions"
    assert call["headers"]["Authorization"] == "Bearer k"
    body = call["json"]
    assert body["model"] == "some-model" and "max_tokens" not in body
    assert body["tools"] == [{"type": "function", "function": {
        "name": "read_file", "description": "Read a file.", "parameters": TOOLS[0].parameters}}]
    roles = [m["role"] for m in body["messages"]]
    assert roles == ["system", "user", "assistant", "tool", "tool", "assistant", "user"]
    assistant = body["messages"][2]
    assert assistant["content"] == "Let me look."
    assert assistant["tool_calls"][0] == {"id": "t1", "type": "function", "function": {
        "name": "read_file", "arguments": json.dumps({"path": "plans/w.md"})}}
    assert body["messages"][3] == {"role": "tool", "tool_call_id": "t1", "content": "# Week"}
    assert reply.text == "hello" and reply.stop == "end" and reply.provider == "openai" and reply.raw is None


def test_openai_no_key_means_no_auth_header():
    http = FakeHTTP(choice({"content": "hi"}))
    OpenAICompatibleModel("local", "http://localhost:11434/v1", session=http).complete("S", HISTORY[:1], TOOLS)
    assert "Authorization" not in http.calls[0]["headers"]


def test_openai_tool_calls_including_broken_arguments():
    message = {"content": None, "tool_calls": [
        {"id": "c1", "type": "function", "function": {"name": "read_file", "arguments": '{"path": "a.md"}'}},
        {"id": "c2", "type": "function", "function": {"name": "read_file", "arguments": '{"path": '}},
        {"id": "c3", "type": "function", "function": {"name": "read_file", "arguments": "[1]"}},
    ]}
    reply = OpenAICompatibleModel("m", session=FakeHTTP(choice(message, "tool_calls"))).complete("S", HISTORY[:1], TOOLS)
    assert reply.stop == "tools" and reply.text == ""
    assert reply.tool_calls[0] == ToolCall("c1", "read_file", {"path": "a.md"})
    assert reply.tool_calls[1].arguments is None and reply.tool_calls[1].error
    assert reply.tool_calls[2].arguments is None


def test_openai_cut_off_and_filtered_replies():
    cut = OpenAICompatibleModel("m", session=FakeHTTP(choice({"content": "part"}, "length"))).complete("S", HISTORY[:1], TOOLS)
    assert cut.stop == "length" and cut.text == "part"
    refused = OpenAICompatibleModel("m", session=FakeHTTP(choice({"content": ""}, "content_filter"))).complete("S", HISTORY[:1], TOOLS)
    assert refused.stop == "refusal"


def test_openai_errors_and_retries(monkeypatch):
    monkeypatch.setattr(models.time, "sleep", lambda s: None)
    with pytest.raises(ModelError, match="rejected the API key"):
        OpenAICompatibleModel("m", session=FakeHTTP((401, "bad key"))).complete("S", HISTORY[:1], TOOLS)
    with pytest.raises(ModelError, match="ZATOPEK_MODEL"):
        OpenAICompatibleModel("m", session=FakeHTTP((404, "no such model"))).complete("S", HISTORY[:1], TOOLS)
    with pytest.raises(ModelError, match="returned 400: bad request"):
        OpenAICompatibleModel("m", session=FakeHTTP((400, "bad request"))).complete("S", HISTORY[:1], TOOLS)
    with pytest.raises(ModelError, match="Unexpected reply"):
        OpenAICompatibleModel("m", session=FakeHTTP((200, {"error": "odd"}))).complete("S", HISTORY[:1], TOOLS)

    http = FakeHTTP((429, "slow down"), ConnectionError("down"), choice({"content": "third time lucky"}))
    assert OpenAICompatibleModel("m", session=http).complete("S", HISTORY[:1], TOOLS).text == "third time lucky"
    assert len(http.calls) == 3

    http = FakeHTTP((503, "busy"), (503, "busy"), (503, "busy"))
    with pytest.raises(ModelError, match="returned 503"):
        OpenAICompatibleModel("m", session=http).complete("S", HISTORY[:1], TOOLS)
    assert len(http.calls) == 3


# ---------- choosing a model ----------
def test_settings_default_to_claude_and_env_beats_the_config_file(home):
    from zatopek import config

    cfg = config.load(home)
    assert models.settings(cfg, {}) == models.Settings("claude", "claude-opus-5-5")
    assert models.settings(cfg, {"ZATOPEK_PROVIDER": "anthropic", "ZATOPEK_MODEL": "claude-sonnet-5-5",
                                 "ZATOPEK_EFFORT": "low"}) == models.Settings("claude", "claude-sonnet-5-5", effort="low")

    (home / "zatopek.toml").write_text('[coach]\nprovider = "openai"\nmodel = "from-file"\nbase_url = "http://localhost:11434/v1"\n')
    cfg = config.load(home)
    assert models.settings(cfg, {}) == models.Settings("openai", "from-file", "http://localhost:11434/v1")
    assert models.settings(cfg, {"ZATOPEK_MODEL": "from-env"}).model == "from-env"
    assert models.settings(cfg, {"ZATOPEK_PROVIDER": "claude", "ZATOPEK_MODEL": ""}).provider == "claude"

    built = models.build(cfg, {"ZATOPEK_API_KEY": "k"})
    assert isinstance(built, OpenAICompatibleModel) and built.api_key == "k"
    assert built.url == "http://localhost:11434/v1/chat/completions"
    assert models.build(cfg, {"OPENAI_API_KEY": "o"}).api_key == "o"


def test_settings_errors(home):
    from zatopek import config

    cfg = config.load(home)
    with pytest.raises(ModelError, match="Unknown provider"):
        models.settings(cfg, {"ZATOPEK_PROVIDER": "skynet"})
    with pytest.raises(ModelError, match="Set ZATOPEK_MODEL"):
        models.settings(cfg, {"ZATOPEK_PROVIDER": "openai"})
    assert models.settings(cfg, {"ZATOPEK_PROVIDER": "openai-compatible", "ZATOPEK_MODEL": "m"}).base_url == models.OPENAI_BASE_URL

    for toml, message in [('[coach]\napi_key = "sk-123"', "never go in this file"),
                          ('[coach]\nflavour = "x"', "unknown setting"),
                          ("[coach]\nmodel = 5", "must be text")]:
        (home / "zatopek.toml").write_text(toml + "\n")
        with pytest.raises(config.ConfigError, match=message):
            config.load(home)


def test_reply_history_shape():
    reply = Reply(text="hi", tool_calls=[ToolCall("1", "read_file", None, "bad json")], stop="tools", provider="openai")
    assert reply.as_history() == {"role": "assistant", "text": "hi", "provider": "openai", "raw": None,
                                  "tool_calls": [{"id": "1", "name": "read_file", "arguments": {}}]}


def test_claude_does_not_hide_unrelated_type_errors():
    with pytest.raises(TypeError, match="something else"):
        ClaudeModel(client=FakeAnthropic(error=TypeError("something else"))).complete("S", HISTORY[:1], TOOLS)
