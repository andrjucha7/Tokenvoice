"""`tokenvoice` command line."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import SESSION_ENV, build
from .client import Unreachable, call

CONTROL = ["toggle", "pause", "play", "back", "forward", "replay", "stop"]


def _status() -> int:
    st = call("GET", "/state")
    np = st.get("now_playing") or {}
    focused = st.get("focused")
    print(f"current: {focused or '-'}")
    print(f"pause on leave: {'on' if st.get('pause_on_leave') else 'off'}")
    for problem in st.get("config_problems") or []:
        print(f"config problem: {problem}")
    if st.get("adapters"):
        print("adapters: " + ", ".join(_adapter(a) for a in st["adapters"]))
    if st.get("models"):
        print(_models(st["models"]))
    ig = call("GET", "/integrations")
    if isinstance(ig.get("items"), list):
        print("integrations: " + ", ".join(f"{i['item']} {i['state']}" for i in ig["items"]))
    if st.get("synth"):
        print("synth: " + ", ".join(f"{lang} {state}" for lang, state in st["synth"].items()))
    if np.get("reply_id"):
        state = "playing" if np["playing"] else "paused"
        print(f"{state}: {np['reply_id']} at {np['position_s']:.1f}s / {np['buffered_s']:.1f}s")
        if np.get("error"):
            print(f"error: {np['error']}")
    for s in st.get("sessions", []):
        mark = "*" if s["focused"] else " "
        live = "" if s["live"] else " (ended)"
        print(f"{mark} {s['label'] or s['id']}{live}")
        for r in s["replies"][:3]:
            print(f"    {r['title']}")
    return 0


def _adapter(a: dict) -> str:
    host = a.get("host") or "local"
    text = f"{a['harness']} {a['adapter']}/{a['version']}" + ("" if host == "local" else f" on {host}")
    if a["update_needed"]:
        fix = "tokenvoice install" if host == "local" else f"tokenvoice remote setup {host}"
        text += f" (update needed: run {fix})"
    return text


def _models(m: dict) -> str:
    if m["state"] == "downloading":
        return f"models: downloading {m['done_bytes'] // 1_000_000}/{m['total_bytes'] // 1_000_000} MB"
    if m["state"] == "failed":
        return f"models: download failed: {m.get('error')} (retry: tokenvoice models)"
    return f"models: {m['state']}"


def _show(name: str, value) -> str:
    return f"speed {value:g}×" if name == "speed" else f"volume {value}%"


def _setting(name: str, arg: str | None) -> int:
    if arg is None:
        print(_show(name, call("GET", "/state")[name]))
        return 0
    if arg in ("up", "down"):
        body = {"step": 1 if arg == "up" else -1}
    else:
        try:
            body = {"value": float(arg) if name == "speed" else int(arg)}
        except ValueError:
            print(f"{name} takes a number, up, down", file=sys.stderr)
            return 1
    res = call("POST", f"/{name}", body)
    if name not in res:
        print(res.get("reason") or res.get("error") or "failed", file=sys.stderr)
        return 1
    print(_show(name, res[name]))
    return 0


def _integrations(args) -> int:
    from . import integrations as ig
    from .client import data_dir, migrate_legacy_data

    home = Path.home()
    if not os.environ.get("TOKENVOICE_HOME"):
        migrate_legacy_data(data_dir())
    tv = ig.for_user(home)
    if args.cmd == "uninstall":
        try:
            report = tv.uninstall()
        except ig.IntegrationError as exc:
            print(f"tokenvoice uninstall: {exc}", file=sys.stderr)
            return 1
        print(ig.uninstall_report(report, home))
        return 1 if report.skipped else 0
    items = [i.strip() for i in args.only.split(",") if i.strip()] if args.only else None
    try:
        print(ig.install_report(tv.install(items), home))
    except ValueError as exc:
        print(f"tokenvoice install: {exc}", file=sys.stderr)
        return 2
    except ig.IntegrationError as exc:
        if exc.report:
            print(ig.install_report(exc.report, home))
        print(f"tokenvoice install stopped: {exc}. `tokenvoice uninstall` undoes what was done.", file=sys.stderr)
        return 1
    return 0


def _remote_commands(sub) -> None:
    """`tokenvoice ssh` and `tokenvoice remote`: dev builds only until M7 (D4, S19)."""
    ssh = sub.add_parser("ssh", help="ssh; logins to a registered remote host get focus tracking")
    ssh.add_argument("argv", nargs=argparse.REMAINDER)
    rem = sub.add_parser("remote", help="let agents on a remote host (VPS) speak on this Mac")
    rsub = rem.add_subparsers(dest="action", required=True)
    rs = rsub.add_parser("setup", help="install the hook on a host over ssh and register it (rerun to rotate its token)")
    rs.add_argument("--name", help="how the host shows in the overview (default: the ssh user)")
    rs.add_argument("dest", nargs=argparse.REMAINDER, help="[ssh options] user@host")
    rf = rsub.add_parser("forget", help="unregister a host and revoke its token")
    rf.add_argument("host")
    rsub.add_parser("list", help="list registered hosts")


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    # A release leaves remote capture out (S19): argparse below doesn't know `ssh` or `remote`.
    # ssh's own flags (-p 2222, -V) would trip argparse, so these two take their args raw.
    if build.REMOTE_HOSTS and argv[:1] == ["ssh"]:
        from . import ssh

        return ssh.main(argv[1:])
    if build.REMOTE_HOSTS and argv[:2] == ["remote", "setup"] and "-h" not in argv and "--help" not in argv:
        from . import remote

        rest, name = argv[2:], None
        if "--name" in rest:
            i = rest.index("--name")
            name, rest = (rest[i + 1] if i + 1 < len(rest) else None), rest[:i] + rest[i + 2:]
        return remote.main(argparse.Namespace(action="setup", name=name, dest=rest))
    p = argparse.ArgumentParser(prog="tokenvoice", description="Speak agent replies aloud.")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("serve", help="run tokenvoiced in the foreground")
    st = sub.add_parser("status", help="show what tokenvoiced is doing")
    st.add_argument("--json", action="store_true")
    for name in CONTROL:
        sub.add_parser(name, help=f"{name} playback in the focused session")
    sub.add_parser("on", help="turn the voice on (quiet until the next reply)")
    sub.add_parser("off", help="turn the voice off everywhere")
    sub.add_parser("voice", help="toggle the voice on or off")
    sub.add_parser("mute", help="mute this terminal's agent session")
    sub.add_parser("unmute", help="unmute this terminal's agent session")
    sp = sub.add_parser("speed", help="set the speech speed: 0.75 to 2, up or down")
    sp.add_argument("value", nargs="?")
    vo = sub.add_parser("volume", help="set the volume in percent: 10 to 100, up or down")
    vo.add_argument("value", nargs="?")
    ins = sub.add_parser("install", help="hook TokenVoice into Claude Code, Codex, Pi and your shell")
    ins.add_argument("--only", metavar="ITEM,...",
                     help="only these: claude, codex, pi, aliases, path (default: the harnesses found, aliases, path)")
    sub.add_parser("uninstall", help="undo what tokenvoice install changed")
    sub.add_parser("models", help="download the voice models, or retry a failed download")
    run = sub.add_parser("run", help="run an agent CLI with focus tracking")
    run.add_argument("argv", nargs=argparse.REMAINDER)
    if build.REMOTE_HOSTS:
        _remote_commands(sub)
    args = p.parse_args(argv)

    if args.cmd == "serve":
        from .daemon import serve

        serve()
        return 0
    if args.cmd in ("install", "uninstall"):
        return _integrations(args)
    if args.cmd == "remote":
        from . import remote

        return remote.main(args)
    if args.cmd == "run":
        from .wrapper import run

        return run(args.argv)
    try:
        if args.cmd == "status":
            if args.json:
                print(json.dumps(call("GET", "/state"), indent=2))
                return 0
            return _status()
        if args.cmd == "models":
            res = call("POST", "/models/download")
            if not res.get("models"):
                print(res.get("error") or "failed", file=sys.stderr)
                return 1
            print(_models(res["models"]))
            return 0
        if args.cmd in ("on", "off", "voice"):
            body = {} if args.cmd == "voice" else {"on": args.cmd == "on"}
            res = call("POST", "/voice", body)
            print("voice on" if res.get("voice") else "voice off")
            return 0
        if args.cmd in ("speed", "volume"):
            return _setting(args.cmd, args.value)
        if args.cmd in ("mute", "unmute"):
            sid = os.environ.get(SESSION_ENV)
            if not sid:
                print(f"not inside an agent session started with `tokenvoice run` ({SESSION_ENV} is unset)",
                      file=sys.stderr)
                return 1
            res = call("POST", "/mute", {"session": sid, "muted": args.cmd == "mute"})
            if not res.get("ok"):
                print(res.get("reason") or res.get("error") or "failed", file=sys.stderr)
                return 1
            print("muted" if res.get("muted") else "unmuted")
            return 0
        res = call("POST", "/command", {"action": args.cmd})
        if not res.get("ok"):
            print(res.get("reason") or res.get("error") or "failed", file=sys.stderr)
            return 1
        return 0
    except Unreachable as exc:
        print(f"tokenvoiced is not running ({exc})", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
