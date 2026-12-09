<p align="center">
  <img src="docs/emil-zatopek-helsinki-1952.jpg" width="100%"
       alt="Emil Zátopek leading the 5,000 metres at the 1952 Helsinki Olympics">
</p>
<p align="center"><sub>Emil Zátopek leading the 5,000 m at the 1952 Helsinki Olympics. He won it,
along with the 10,000 m and the marathon.</sub></p>

# Zatopek

[![tests](https://github.com/jakewagner/zatopek/actions/workflows/test.yml/badge.svg)](https://github.com/jakewagner/zatopek/actions/workflows/test.yml)

**Turn the AI you already use into a running coach that knows your training and puts every
workout on your Garmin watch.**

Zatopek gives Claude, ChatGPT or Gemini what a coach needs: your runs, sleep and recovery from
Garmin, a week-by-week plan it can write and adjust, and a way to send each session to your
watch with pace and heart rate alerts. You talk to it the way you'd talk to a coach.

It runs on your own computer. No account, no subscription, nothing to host. Your plan lives in
a folder of plain text files that you own.

## Hand it to your agent

If you use a coding agent such as Claude Code, Codex or Antigravity, point it at this repo or
paste this:

```text
Install Zatopek (https://github.com/jakewagner/zatopek) on this computer. It is a running coach
that runs as a local MCP server for my AI app.

1. Download the install script, read it, then run it with --yes so it asks nothing.
   It needs Python 3.12 or newer.
     macOS / Linux:
       curl -fsSL https://raw.githubusercontent.com/jakewagner/zatopek/main/install.sh -o install.sh
       bash install.sh --yes
     Windows (PowerShell):
       irm https://raw.githubusercontent.com/jakewagner/zatopek/main/install.ps1 -OutFile install.ps1
       powershell -ExecutionPolicy Bypass -File install.ps1 --yes
   It installs into its own folder, creates my training folder (~/zatopek-training) and
   registers Zatopek with Claude Code, Codex and Antigravity if they are installed.
2. If my AI app is not one of those, follow the steps the script prints for it.
3. Never ask me for my Garmin password or API key, and do not read or handle them. Tell me to
   run `zatopek setup` in my own terminal to connect Garmin.
4. Tell me to start a new chat in my AI app and say hello to my coach.
```

To install it yourself, use the [two-line install](#install-in-two-lines) below.

## A week with your coach

A typical exchange:

> **You:** Legs are heavy after Sunday's long run. Can we move Thursday's threshold session?
>
> **Coach:** Your sleep and HRV have both dipped since Sunday, so yes. I've moved the
> 2 x 2 km threshold to Saturday and made Thursday an easy 8 km. Want me to send the new week
> to your watch?
>
> **You:** Yes.
>
> **Coach:** Sent. Thursday and Saturday are updated on your Garmin calendar.

Behind that chat, the week is a text file:

````markdown
# Week 3: base, about 45 km

```garmin
2027-03-02 | Easy + strides  | 8E + 4x(0:20R + 1:40JG)
2027-03-04 | Easy            | 8E
2027-03-06 | Threshold 2x2km | 3E + 2x(2T + 2:00JG) + 2E
2027-03-07 | Long run        | 18E
```
````

Each line is a date, a name and a workout. `3E + 2x(2T + 2:00JG) + 2E` reads as 3 km easy,
then twice through 2 km at threshold pace with a 2 minute jog, then 2 km easy. On your watch it
becomes a structured workout that alerts you the moment you drift off your pace or heart rate.

## Your coach, your plan, your data

- **Bring your own AI.** Zatopek plugs into the app you already have. No second subscription
  and no AI API key.
- **Own your plan.** It's plain text in a folder on your computer, kept in git so any change
  can be undone. Stop using Zatopek tomorrow and you keep everything.
- **Coaching from real data.** Before it tells you what to run next, the coach reads what you
  actually did: activities, sleep, HRV and more, through Garmin's official API.
- **Instructions you can read.** The coach's playbook is a text file in your folder. Edit it
  and your coach changes.
- **You approve every send.** Nothing reaches your watch without a yes from you.

## Install in two lines

You need Python 3.12 or newer, a Garmin account, and one of the AI apps listed below.

**macOS and Linux**

```sh
curl -fsSL https://raw.githubusercontent.com/jakewagner/zatopek/main/install.sh -o install.sh
bash install.sh
```

**Windows** (in PowerShell)

```powershell
irm https://raw.githubusercontent.com/jakewagner/zatopek/main/install.ps1 -OutFile install.ps1
powershell -ExecutionPolicy Bypass -File install.ps1
```

The script installs Zatopek into its own folder, then walks you through four steps. Skip any
of them and come back later.

1. **Training folder.** Creates it with the starter files (default `~/zatopek-training`).
2. **Garmin data.** Asks for a Personal API key, which can only read your own data, and saves
   it on your computer.
3. **Workouts to your watch.** Logs in to Garmin once so plans can be sent. Your password isn't
   stored.
4. **Your AI app.** Finds Claude Code, Codex or Antigravity and connects them for you, and
   shows the steps for any other app.

Then open a new chat in your AI app and say hello. **Your first chat is an interview**: goal
race, recent results, weekly volume, injuries. The coach looks at your recent Garmin data, sets
your pace and heart rate targets, and writes your first week.

Run the script again any time to update. It never overwrites your training folder or a saved
key.

## Works with Claude, ChatGPT and Gemini

Zatopek is an MCP server: a small program your AI app starts on your computer to give the coach
its tools. The desktop and terminal versions of all three big AI apps support that.

| You use | Connect it in | Reach your coach from your phone with |
|---|---|---|
| Claude | Claude Desktop, or Claude Code | Remote Control: type `/remote-control` in Claude Code, then open the Code tab in the Claude app |
| ChatGPT | The ChatGPT desktop app, or Codex | Remote connections: Settings > Connections > Control this Mac or PC, then open Codex in the ChatGPT mobile app |
| Gemini | Antigravity (app or `agy` in a terminal) | Remote Control: type `/remote-control` in Antigravity, then open the link it prints |
| Something else | Any app that can launch a local MCP server | Depends on the app |

`zatopek connect` prints the exact steps for each app, with your own paths filled in.

### On your phone

- **Remote control is the route.** The web and phone versions of these apps can't reach a
  program on your computer. With remote control, your phone drives the session on your
  computer, where Zatopek is.
- **Keep your computer on and awake** while you chat from your phone. Your watch doesn't need
  it: workouts already sent stay on the watch.
- **Some apps need a paid plan for remote control**, and each has its own setup. Their docs:
  [Claude](https://code.claude.com/docs/en/remote-control),
  [ChatGPT](https://learn.chatgpt.com/codex/remote-connections),
  [Antigravity](https://antigravity.google/docs/remote-control/).

## Under the hood

```
your AI app  ──►  zatopek, on your computer                             Garmin
                    AGENTS.md      coach's instructions
                    zatopek.toml   your targets
                    plans/         week plans      ──────────────►  workouts on your calendar and watch
                    log/           what happened   ◄── official API ──  activities, sleep, HRV
```

Workouts are written in the syntax from [Tarpan](https://tarpan.app/), a workout builder for
runners: steps joined with `+`, repeats as `Nx(...)`, and a pace code on every step (`E` easy,
`M` marathon, `T` threshold, `I` interval, `R` repetition, `JG` jog). Your own numbers for each
code live in `zatopek.toml`:

```toml
[targets.hr]
E = [100, 145]          # easy runs alert outside 100-145 bpm

[targets.pace]
T = ["5:10", "5:25"]    # threshold steps alert outside 5:10-5:25 per km
```

Your coach sets these in your first chat and updates them as you get fitter. The full syntax
is in [`reference/tarpan-syntax.md`](src/zatopek/scaffold/reference/tarpan-syntax.md), which is
also copied into your training folder. Distances are in kilometres only for now.

Sending a plan again replaces what was sent for it before, and removes sessions you deleted
from the plan. Zatopek only ever touches workouts it created itself.

### Limits on the coach

Through Zatopek the coach has no shell and no general internet access. It can only:

- list and read files in your training folder (hidden files are off limits);
- write markdown files and `zatopek.toml` there (a broken `zatopek.toml` is rejected);
- check a plan, and send a plan to Garmin **after you say yes**;
- list what's scheduled on your Garmin calendar;
- read your Garmin data through the official read-only API;
- save its changes to the folder's git history.

Sending a plan takes two steps. The coach first gets a preview that sends nothing, and is told
to send only after you agree. Most AI apps also ask you before a tool changes anything. Keep
that switched on for `push_plan`: Zatopek can't check that a human said yes.

## The fine print

- **It's early.** Zatopek grew out of the author's own training scripts. The test suite and
  both install scripts run on macOS, Linux and Windows on every change. The AI app steps have
  only been tried for real with Claude Code on macOS; the ChatGPT and Gemini steps follow those
  apps' documentation as of December 2026. Reports are welcome.
- **Reading Garmin data is official.** It uses Garmin's Personal API with a key you create.
- **Sending workouts is not.** Garmin's Personal API is read-only, so sending uses the community
  [`garminconnect`](https://github.com/cyberjunky/python-garminconnect) library. Garmin doesn't
  support it and it can break when they change their login. If it does, your plans and data
  still work, and you'd add workouts to the watch by hand until it's fixed.
- **Your credentials stay on your computer**, outside your training folder. Your Garmin password
  is never stored.
- **Your data goes to the AI you connect.** Your plans, logs and Garmin data are read by
  whichever AI app you use. Pick one you trust with them.
- **This is not medical advice.** The coach is an AI model and can be wrong. It is not a doctor
  or a physiotherapist. Talk to a professional about pain, injury or any health condition, and
  before starting hard training if you have any doubt.

## Commands

The install script and your coach cover day-to-day use, so you'll rarely need these.

<details>
<summary>All commands</summary>

| Command | What it does |
|---|---|
| `zatopek setup` | Guided setup: training folder, Garmin, and your AI app. Safe to run again. `--yes` asks nothing |
| `zatopek connect [app]` | Show how to connect Claude, ChatGPT, Gemini or another AI app |
| `zatopek login` | Log in to Garmin once |
| `zatopek check <plans>` | Read plans and print every step with its target |
| `zatopek push <plans>` | Dry run. Add `--push` to send to Garmin and schedule |
| `zatopek calendar <plans>` | Dry run. Add `--push` to sync to a CalDAV calendar (needs the `calendar` extra) |
| `zatopek scheduled list\|clear` | Show or clear scheduled workouts on the Garmin calendar |
| `zatopek workouts list\|backup\|delete` | Manage the Garmin workout library |
| `zatopek init [dir]` | Create a training folder from the starter files, without the rest of setup |
| `zatopek serve` | The server your AI app starts. You don't run it yourself |

</details>

To remove Zatopek, delete its folder and take "zatopek" out of your AI app's server list. The
folder is `~/.zatopek` on macOS and Linux (plus the link at `~/.local/bin/zatopek`), and
`%LOCALAPPDATA%\zatopek` on Windows (plus its `bin` entry in your user PATH). Your training
folder is yours and is left alone.

## The name

Emil Zátopek won the 5,000 m, the 10,000 m and the marathon at the 1952 Helsinki Olympics.
Nobody else has won all three at one Games, and the marathon was the first he had ever run.
He was famous for interval training: session after session of hard repeats with short jogs in
between. This project takes one line of that kind of session and puts it on your wrist.

## Contributing

```sh
git clone https://github.com/jakewagner/zatopek && cd zatopek
python -m venv .venv && .venv/bin/pip install -e ".[dev,calendar]"
.venv/bin/pytest
```

The tests never talk to Garmin, a calendar server or a model provider.

## Licence and credits

MIT. See [LICENSE](LICENSE).

- The workout syntax comes from [Tarpan](https://tarpan.app/). Zatopek reads a subset of it (no
  power zones) with its own parser.
- Header photo: Emil Zátopek at the 1952 Helsinki Olympics, unknown photographer / Lehtikuva,
  public domain, via
  [Wikimedia Commons](https://commons.wikimedia.org/wiki/File:Emil-Zatopek-1952-5000m.jpg).
  Cropped.

Zatopek is not affiliated with or endorsed by Garmin or Tarpan, and has no connection to Emil
Zátopek's estate.
