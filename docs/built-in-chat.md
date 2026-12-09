# The built-in chat

Most people use Zatopek through an AI app they already have (see the [README](../README.md)).
If you'd rather not, `zatopek chat` is a coach in your terminal that uses the same tools. It
works with Claude or with any server that speaks the OpenAI chat format, including models that
run on your own machine.

```sh
zatopek chat                  # a conversation; /new starts a fresh one
zatopek chat -m "How did my week go?"   # one message, then exit
```

## Settings

Settings come from environment variables, or from a `[coach]` table in `zatopek.toml`. API keys
only ever come from the environment.

| Setting | Environment variable | Notes |
|---|---|---|
| `provider` | `ZATOPEK_PROVIDER` | `claude` (default) or `openai` for any OpenAI-compatible server |
| `model` | `ZATOPEK_MODEL` | Claude defaults to `claude-opus-5-5`. Required for `openai` |
| `base_url` | `ZATOPEK_BASE_URL` | `openai` only. Defaults to OpenAI's own API |
| `effort` | `ZATOPEK_EFFORT` | Claude only: `low`, `medium`, `high`, `xhigh` or `max` |
| (key) | `ZATOPEK_API_KEY` | `openai` only. Falls back to `OPENAI_API_KEY`. Local servers need none |

```sh
# Claude: sign in once, or set a key
ant auth login                      # or: export ANTHROPIC_API_KEY=...

# OpenAI
export ZATOPEK_PROVIDER=openai ZATOPEK_MODEL=<model name> ZATOPEK_API_KEY=...

# Any other provider with an OpenAI-compatible API (OpenRouter, Gemini, Mistral, Groq...)
export ZATOPEK_PROVIDER=openai ZATOPEK_BASE_URL=https://openrouter.ai/api/v1 \
       ZATOPEK_MODEL=<model name> ZATOPEK_API_KEY=...

# A model on your own machine, e.g. through Ollama (no key, nothing leaves your computer)
export ZATOPEK_PROVIDER=openai ZATOPEK_BASE_URL=http://localhost:11434/v1 ZATOPEK_MODEL=<model name>
```

## Things to know

- The model needs to support tool calling.
- Coaching quality depends on the model you choose. Small local models may struggle with the
  weekly review.
- With Claude, a request declined by a safety filter is retried on the model Anthropic
  recommends. This is a beta feature that Zatopek turns on.
- Sending a plan to Garmin always asks you first, in the terminal.
