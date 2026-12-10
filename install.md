# zatopek

> An AI running coach that keeps a training plan in plain text and puts each workout on a Garmin
> watch. It runs on the user's own computer as a local MCP server for the AI app they already use.

I want you to install Zatopek for me. Execute all the steps below autonomously.

OBJECTIVE: Install Zatopek on this computer, create my training folder, and register Zatopek as
a local MCP server with the AI apps I have.

DONE WHEN: `zatopek --version` prints a version, my training folder contains `zatopek.toml`, and
"zatopek" appears in my AI app's list of MCP servers.

## TODO

- [ ] Check that Python 3.12 or newer is available
- [ ] Download the install script and read it
- [ ] Run it with `--yes`
- [ ] Verify the install
- [ ] Connect any AI app the script could not connect itself
- [ ] Tell me how to connect Garmin and how to start

## Rules

- You must never ask me for my Garmin password or my Garmin API key, and you must never read,
  store or type them. I enter those myself, in my own terminal, in the last step.
- You must not install system software (such as Python) without asking me first.
- If a step fails, stop and show me the error. Do not work around it.

## 1. Check Python

Zatopek needs Python 3.12 or newer.

```sh
python3 --version        # macOS and Linux
py -3 --version          # Windows
```

If it is missing or older, stop and tell me to install it from https://www.python.org/downloads/.

## 2. Download the install script and read it

macOS and Linux:

```sh
curl -fsSL https://github.com/jakewagner/zatopek/releases/latest/download/install.sh -o install.sh
```

Windows (PowerShell):

```powershell
irm https://github.com/jakewagner/zatopek/releases/latest/download/install.ps1 -OutFile install.ps1
```

You must read the script before running it. It should only create a private Python environment,
install a Zatopek release from `github.com/jakewagner/zatopek` and its pinned dependencies from
PyPI (each download checked against a fingerprint), add a `zatopek` command (on Windows, by
adding one folder to my user PATH), and run `zatopek setup`. If it does anything else, stop and
tell me.

## 3. Run it with `--yes`

`--yes` asks no questions and leaves the Garmin steps for me.

```sh
bash install.sh --yes                                            # macOS and Linux
powershell -ExecutionPolicy Bypass -File install.ps1 --yes       # Windows
```

What it does:

- installs into `~/.zatopek` (Windows: `%LOCALAPPDATA%\zatopek`);
- creates my training folder at `~/zatopek-training`, or uses it if it is already a training
  folder (to use another folder, set the `ZATOPEK_HOME` environment variable first);
- registers Zatopek with Claude Code, Codex and Antigravity if their commands are installed.

Running it again is safe. It updates Zatopek and never overwrites my training folder.

## 4. Verify the install

macOS and Linux:

```sh
~/.local/bin/zatopek --version
ls ~/zatopek-training/zatopek.toml
```

Windows (PowerShell):

```powershell
& "$env:LOCALAPPDATA\zatopek\bin\zatopek.cmd" --version
Test-Path "$HOME\zatopek-training\zatopek.toml"
```

Then check that "zatopek" is in the server list of each AI app that was connected, using that
app's own command. For Claude Code that is `claude mcp list`.

## 5. Connect any other AI app

If the app I use was not connected in step 3 (for example Claude Desktop or the ChatGPT desktop
app), run this and follow what it prints for that app:

```sh
~/.local/bin/zatopek connect                                     # macOS and Linux
& "$env:LOCALAPPDATA\zatopek\bin\zatopek.cmd" connect            # Windows
```

Zatopek only works with apps that can start a local MCP server. Web-only apps can't use it.

## 6. Hand back to me

Tell me these three things, in plain words:

1. Where my training folder is.
2. To connect Garmin, I need to run `zatopek setup` myself in my own terminal. It asks for my
   Garmin key and login there. I should never paste them into a chat.
3. To start, I need to open a new chat or session in my AI app and say hello. Zatopek only
   loads in a new session, and my coach begins with a short interview.

EXECUTE NOW: Complete the above TODO list to achieve: `zatopek --version` prints a version, my
training folder contains `zatopek.toml`, and "zatopek" appears in my AI app's list of MCP servers.
