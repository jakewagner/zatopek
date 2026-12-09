# Zatopek

A running coach that lives in a git repo. You keep your training plans as plain text, the AI
you already use acts as the coach, and each week's workouts land on your Garmin watch.

- **Plans are text files you own.** One markdown file per week, in your own private repo.
- **Your AI is the coach.** Zatopek plugs into the AI app you already have: Claude, ChatGPT or
  Gemini. You talk to your coach there, and Zatopek itself needs no model API key. There is also
  a built-in chat for any model provider, including models running on your own machine.
- **Nothing to host.** It runs on your own computer, and your AI app starts it when needed. You
  can still reach your coach from your phone through your AI app's remote control.
- **Workouts go to your watch.** A one-line syntax such as `3E + 4x(1I + 0.4JG) + 2E` becomes a
  structured Garmin workout with heart rate and pace alerts, scheduled on the right day.

Status: early, and not yet published as a package.

## How it works

```
your AI app  ──►  zatopek, on your computer                             Garmin
                    AGENTS.md      coach's instructions
                    zatopek.toml   your targets
                    plans/         week plans      ──────────────►  workouts on your calendar and watch
                    log/           what happened   ◄── official API ──  activities, sleep, HRV
```

Your AI gets a short list of tools: read and write the plan files, check a plan, send a plan to
Garmin, and read your Garmin data. Its coaching instructions come from `AGENTS.md` in your
training repo, so you can read and change how your coach thinks.

## Quick start

You need a Mac or Linux computer with Python 3.12 or newer, a Garmin account, and one of the AI
apps in the table below.

```sh
curl -fsSL https://raw.githubusercontent.com/jakewagner/zatopek/main/install.sh -o install.sh
bash install.sh
```

That one script does everything. It installs Zatopek into its own folder (`~/.zatopek`), then
walks you through four steps, each of which you can skip:

1. **Training folder.** Creates it with the starter files (default `~/zatopek-training`).
2. **Garmin data.** Asks for a Personal API key, which only reads your own data, and saves it on
   your computer.
3. **Workouts to your watch.** Logs in to Garmin once so plans can be sent. Your password isn't stored.
4. **Your AI app.** Finds Claude Code, Codex or Antigravity and connects them for you, or shows
   the steps for other apps.

Run it again any time to update. It never overwrites your training folder or a saved key. To do
only the guided part later, run `zatopek setup`.

On Windows the script doesn't apply. Create a Python environment, install from
`https://github.com/jakewagner/zatopek/archive/refs/heads/main.tar.gz` with `pip`, and run
`zatopek setup`. This hasn't been tested on Windows yet.

Then open a new chat in your AI app and say hello. **The first time, your coach runs a one-time
setup**: it interviews you (goal race, recent results, weekly volume, injuries), looks at your
recent Garmin data, fills in your profile, sets your targets and writes a first week. It does
this whatever your first message is, and picks up your question afterwards. To run it again
later, use the `setup` prompt.

## Which AI apps work

Zatopek is an MCP server that runs on your computer, which all three of the big AI apps can use
from their desktop or terminal versions. `zatopek connect` prints the steps with your own paths
filled in.

| You use | Connect it in | Reach your coach from your phone with |
|---|---|---|
| Claude | Claude Desktop, or Claude Code | Remote Control: type `/remote-control` in Claude Code, then open the Code tab in the Claude app |
| ChatGPT | The ChatGPT desktop app, or Codex | Remote connections: Settings > Connections > Control this Mac or PC, then open Codex in the ChatGPT mobile app |
| Gemini | Antigravity (app or `agy` in a terminal) | Remote Control: type `/remote-control` in Antigravity, then open the link it prints |
| Something else | Any app that can launch a local MCP server | Depends on the app |

Things to know:

- **The web and phone apps can't connect on their own.** They can't reach a server that runs on
  your computer. Remote control gets round that: your phone drives the session on your
  computer, where Zatopek is.
- **Your computer has to be on and awake** while you chat from your phone. Your watch doesn't
  need it: workouts already sent stay on the watch.
- **Remote control needs a paid plan on some apps**, and each app has its own setup. Their docs:
  [Claude](https://code.claude.com/docs/en/remote-control),
  [ChatGPT](https://learn.chatgpt.com/codex/remote-connections),
  [Antigravity](https://antigravity.google/docs/remote-control/).
- **Only the Claude Code steps have been tested by the author so far.** The ChatGPT and Gemini
  steps follow those apps' documentation as of December 2026. Reports are welcome.

### What the coach is allowed to do

Through Zatopek the coach has no shell and no general internet access. It can only:

- list and read files in your training repo (hidden files are off limits);
- write markdown files and `zatopek.toml` there (a broken `zatopek.toml` is rejected);
- check a plan, and send a plan to Garmin **after you say yes**;
- list what's scheduled on your Garmin calendar;
- read your Garmin data through the official read-only API;
- commit its changes to git.

Sending a plan is two steps: the coach first gets a preview that sends nothing, and is told to
send only after you agree. Most AI apps also ask you before a tool changes anything. Keep that
switched on for `push_plan`: Zatopek can't check that a human said yes.

Your plans, logs and Garmin data go to whichever AI you connect. Pick one you trust with them.

## The built-in chat

If you'd rather not use an AI app, `zatopek chat` is a coach in your terminal that uses the same
tools. It works with Claude or with any server that speaks the OpenAI chat format. Settings come
from environment variables, or from a `[coach]` table in `zatopek.toml`. API keys only ever come
from the environment.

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

The model needs to support tool calling. Coaching quality depends on the model you choose;
small local models may struggle with the weekly review. With Claude, a request declined by a
safety filter is retried on the model Anthropic recommends (a beta feature that Zatopek turns on).

A coding agent such as Claude Code can also work in the training repo directly, without the
server: the same instructions apply (`AGENTS.md`, with a `CLAUDE.md` that points to it).

## Week plans

A week plan is your notes plus a fenced `garmin` block of `date | session name | workout` lines:

````markdown
# Week 3: base, about 45 km

```garmin
2027-03-02 | Easy + strides  | 8E + 4x(0:20R + 1:40JG)
2027-03-02 | Strength        | @strength
2027-03-04 | Threshold 2x2km | 3E + 2x(2T + 2:00JG) + 2E
2027-03-06 | Long run        | 18E
```
````

Workouts use the workout syntax from [Tarpan](https://tarpan.app/), a workout builder for
runners: steps joined with `+`, repeats as `Nx(...)`, and a pace code on
every step (`E` easy, `M` marathon, `T` threshold, `I` interval, `R` repetition, `JG` jog).
What each code means for you is set in `zatopek.toml`:

```toml
[targets.hr]
E = [100, 145]          # easy runs alert outside 100-145 bpm

[targets.pace]
T = ["5:10", "5:25"]    # threshold steps alert outside 5:10-5:25 per km
```

`@strength` is a marker: a non-run session that gets a slot on the calendar. The full syntax is
in [`reference/tarpan-syntax.md`](src/zatopek/scaffold/reference/tarpan-syntax.md). Distances are
in kilometres only for now.

## Commands

| Command | What it does |
|---|---|
| `zatopek init [dir]` | Create a training repo from the starter template |
| `zatopek setup` | Guided setup: training folder, Garmin, and your AI app. Safe to run again |
| `zatopek connect [app]` | Show how to connect Claude, ChatGPT, Gemini or another AI app |
| `zatopek serve` | The server your AI app starts. You rarely run it yourself. `--http` serves on `127.0.0.1:8000` instead |
| `zatopek chat` | Talk to the coach. `-m "message"` sends one message and exits; `/new` starts a fresh conversation |
| `zatopek check <plans>` | Parse plans and print every step with its target |
| `zatopek push <plans>` | Dry run. Add `--push` to upload and schedule on Garmin |
| `zatopek calendar <plans>` | Dry run. Add `--push` to sync to a CalDAV calendar (needs `pip install "zatopek[calendar]"`) |
| `zatopek login` | Log in to Garmin once |
| `zatopek scheduled list\|clear` | Show or clear scheduled workouts on the Garmin calendar |
| `zatopek workouts list\|backup\|delete` | Manage the Garmin workout library |

Pushing a plan again replaces what was pushed for it before, and removes sessions you deleted
from the plan. Zatopek only ever touches workouts it created itself; it tracks them in
`garmin/pushed.json`.

## What you should know about Garmin

- **Reading data is official.** It uses Garmin's Personal API with a key you create.
- **Pushing workouts is not.** Garmin's Personal API is read-only, so pushing uses the
  community [`garminconnect`](https://github.com/cyberjunky/python-garminconnect) library. Garmin
  doesn't support it and it can break when they change their login. If it does, you can still
  read data and still read your plans; you'd add workouts to the watch by hand until it's fixed.
- **Your credentials stay on your machine**, outside the repo. Your Garmin password is never stored.

## Not medical advice

Zatopek is a tool for planning your own training. The coach is an AI model and can be wrong.
It is not a doctor or a physiotherapist. Talk to a professional about pain, injury or any
health condition, and before starting hard training if you have any doubt.

## Development

```sh
git clone https://github.com/jakewagner/zatopek && cd zatopek
python -m venv .venv && .venv/bin/pip install -e ".[dev,calendar]"
.venv/bin/pytest
```

The tests never talk to Garmin, a calendar server or a model provider.

## Licence

MIT. See [LICENSE](LICENSE).

## Credits

The workout syntax comes from [Tarpan](https://tarpan.app/). Zatopek reads a subset of it
(no power zones) with its own parser.

Zatopek is not affiliated with or endorsed by Garmin or Tarpan.
