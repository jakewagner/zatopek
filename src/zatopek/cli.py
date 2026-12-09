"""The ``zatopek`` command."""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date
from pathlib import Path

from . import __version__, calsync, config, garmin, onboarding
from .coach import Coach, ModelError, build as build_model
from .plan import PlanError, parse_rows, read_plan
from .tarpan import TarpanError


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="zatopek", description="Plain-text training plans, pushed to your Garmin.")
    p.add_argument("--version", action="version", version=f"zatopek {__version__}")
    p.add_argument("--home", metavar="DIR", help="training repo (default: $ZATOPEK_HOME, or found from the current folder)")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("init", help="create a new training repo")
    s.add_argument("dir", nargs="?", default=".", help="where to create it (default: here)")

    s = sub.add_parser("check", help="parse plans and print what would be pushed")
    s.add_argument("plans", nargs="+")

    s = sub.add_parser("push", help="upload and schedule a plan's sessions on Garmin (dry run unless --push)")
    s.add_argument("plans", nargs="+")
    s.add_argument("--push", action="store_true", help="really upload; without it nothing is sent")

    s = sub.add_parser("calendar", help="sync plans to a CalDAV calendar (dry run unless --push)")
    s.add_argument("plans", nargs="+")
    s.add_argument("--push", action="store_true", help="really write; without it nothing is sent")

    sub.add_parser("login", help="log in to Garmin once (password and MFA code)")

    s = sub.add_parser("chat", help="talk to the built-in coach (works with any model provider)")
    s.add_argument("-m", "--message", help="send one message, print the reply and exit")

    s = sub.add_parser("serve", help="run as an MCP server, so the AI app you already use can be the coach")
    s.add_argument("--http", action="store_true", help="serve over HTTP on this machine instead of stdin/stdout")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)

    s = sub.add_parser("setup", help="guided first-time setup: training folder, Garmin, and your AI app")
    s.add_argument("--skip-garmin", action="store_true", help="don't ask for the Garmin key or login")
    s.add_argument("--skip-connect", action="store_true", help="don't connect AI apps, just show how")

    s = sub.add_parser("connect", help="show how to connect Claude, ChatGPT, Gemini or another AI app")
    s.add_argument("app", nargs="?", choices=["claude", "chatgpt", "gemini", "other"], help="default: all of them")

    s = sub.add_parser("scheduled", help="list or clear workouts scheduled on the Garmin calendar")
    s.add_argument("action", choices=["list", "clear"])
    s.add_argument("--from", dest="start", default=None, metavar="YYYY-MM-DD", help="default: today")
    s.add_argument("--months", type=int, default=12)
    s.add_argument("--yes", action="store_true", help="required for clear")

    s = sub.add_parser("workouts", help="list, back up or delete workouts in the Garmin library")
    s.add_argument("action", choices=["list", "backup", "delete"])
    s.add_argument("ids", nargs="*")
    s.add_argument("--yes", action="store_true", help="required for delete")
    return p


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return _run(args) or 0
    except (PlanError, TarpanError, config.ConfigError, calsync.CalendarError, ModelError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


def _run(args) -> int | None:
    if args.command == "init":
        return _init(Path(args.dir))
    if args.command == "login":
        print(garmin.login())
        return None
    if args.command == "serve":
        return _serve(args)
    if args.command == "setup":
        from .wizard import Wizard

        Wizard().run_all(args.home, skip_garmin=args.skip_garmin, skip_connect=args.skip_connect)
        return None
    cfg = config.load(args.home)
    if args.command == "connect":
        from . import connect

        print(connect.guide(cfg.root, args.app))
        return None
    if args.command == "chat":
        return _chat(args, cfg)
    if args.command == "check":
        for plan in args.plans:
            _show(read_plan(plan), cfg, plan)
        return None
    if args.command == "push":
        return _push(args, cfg)
    if args.command == "calendar":
        return _calendar(args, cfg)
    if args.command == "scheduled":
        return _scheduled(args)
    return _workouts(args, cfg)


def _init(dest: Path) -> None:
    made, kept = onboarding.create(dest)
    print(f"\n{made} file(s) created, {kept} kept.")
    print("Next: run `zatopek connect` in this folder to hook up Claude, ChatGPT or Gemini, then say hello.\n"
          "The coach will interview you and fill in your profile. (`zatopek chat` is a built-in alternative.)")


def _serve(args) -> None:
    from . import server  # imported here so the other commands don't pay for it

    home = args.home or os.environ.get(config.HOME_ENV)
    if home:
        home = Path(home).expanduser()
        if not (home / config.CONFIG_NAME).is_file() and onboarding.is_empty(home):
            # A fresh deployment: an empty data folder gets the starter files, and the
            # coach runs the first-time setup when the athlete first says hello.
            made, _ = onboarding.create(home, out=lambda line: None)
            print(f"Created a new training repo in {home} ({made} files).", file=sys.stderr)
    cfg = config.load(home)
    server.serve(cfg.root, http=args.http, host=args.host, port=args.port)


def _chat(args, cfg) -> None:
    model = build_model(cfg)
    interactive = sys.stdin.isatty()

    def confirm(question: str) -> bool:
        if not interactive:
            print(f"{question}\n(Not sent: nobody is here to confirm.)", file=sys.stderr)
            return False
        return input(f"\n{question}\nSend? [y/N] ").strip().lower() in ("y", "yes")

    coach = Coach(cfg, model, confirm, on_tool=lambda name: print(f"  [{name}]", file=sys.stderr))
    if args.message:
        print(coach.send(args.message))
        return
    print(f"Coach ready ({model.provider}: {model.name}). /new starts a fresh conversation, /quit leaves.")
    while True:
        try:
            text = input("\nyou> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if not text:
            continue
        if text in ("/quit", "/exit"):
            return
        if text == "/new":
            coach.reset()
            print("Started a fresh conversation.")
            continue
        try:
            print(f"\ncoach> {coach.send(text)}")
        except ModelError as e:
            print(f"error: {e}", file=sys.stderr)


def _show(rows, cfg, plan) -> None:
    if not rows:
        raise PlanError(f"{plan}: no ```garmin block with sessions found")
    parsed = parse_rows(rows, cfg.markers)
    for row in rows:
        print(f"{row.date}  {row.name}  [{row.body}]")
        if row.marker is not None:
            marker = cfg.markers[row.marker]
            print(f"  {marker.minutes} min marker: {marker.name}")
        else:
            print("\n".join(garmin.describe(parsed[row.key], cfg)))


def _push(args, cfg) -> None:
    plans = [(plan, read_plan(plan)) for plan in args.plans]
    for plan, rows in plans:  # every plan must parse before anything is sent
        _show(rows, cfg, plan)
    if not args.push:
        print("\nDry run. Add --push to upload.")
        return
    client = garmin.connect()
    for _, rows in plans:
        garmin.push(rows, cfg, client)


def _calendar(args, cfg) -> None:
    rows = [row for plan in args.plans for row in read_plan(plan)]
    events = calsync.build_events(rows, cfg)
    for ev in events:
        print(f'{ev["start"]:%a %Y-%m-%d %H:%M}  {ev["minutes"]:>3} min  {ev["summary"]}')
    if not events:
        raise PlanError("No sessions found in the given plans")
    if not args.push:
        print("\nDry run. Add --push to write to the calendar.")
        return
    counts = calsync.sync(events, cfg, calsync.open_calendar(cfg))
    print(f'created {counts["created"]}, updated {counts["updated"]} (times kept), '
          f'moved {counts["moved"]}, deleted {counts["deleted"]}')


def _scheduled(args) -> None:
    start = date.fromisoformat(args.start) if args.start else date.today()
    client = garmin.connect()
    items = garmin.scheduled(client, start, args.months)
    for item in items:
        print(f'{item["date"]}  id={item["id"]}  {item.get("title")}')
    print(f"{len(items)} scheduled workout(s) from {start}")
    if args.action == "clear":
        if not args.yes:
            print("Dry run. Re-run with --yes to unschedule. Workouts in the library are kept.")
            return
        for item in items:
            client.unschedule_workout(item["id"])
        print(f"Unscheduled {len(items)}.")


def _workouts(args, cfg) -> int | None:
    if args.action == "delete" and not args.yes:
        print("Refusing without --yes")
        return 1
    client = garmin.connect()
    if args.action == "list":
        workouts = garmin.all_workouts(client)
        for w in sorted(workouts, key=lambda w: w.get("updatedDate") or ""):
            sport = (w.get("sportType") or {}).get("sportTypeKey", "?")
            print(f'{w["workoutId"]}  {sport:18}  {(w.get("updatedDate") or "")[:10]}  {w.get("workoutName")}')
        print(f"{len(workouts)} workouts")
    elif args.action == "backup":
        folder = cfg.root / "garmin" / "library-backup"
        folder.mkdir(parents=True, exist_ok=True)
        workouts = garmin.all_workouts(client)
        for w in workouts:
            full = client.get_workout_by_id(w["workoutId"])
            (folder / f'{w["workoutId"]}.json').write_text(json.dumps(full, indent=1), encoding="utf-8")
        print(f"Backed up {len(workouts)} workouts to {folder}")
    else:
        failed = []
        for workout_id in args.ids:
            try:
                client.delete_workout(int(workout_id))
            except Exception as e:
                failed.append((workout_id, str(e)[:80]))
        print(f"Deleted {len(args.ids) - len(failed)}")
        for workout_id, err in failed:
            print(f"FAILED {workout_id}: {err}")
        return 1 if failed else None
    return None


if __name__ == "__main__":
    sys.exit(main())
