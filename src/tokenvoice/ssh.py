"""`tokenvoice ssh`: an interactive login to a registered host runs inside the focus-tracking
wrapper with a reverse tunnel back to tokenvoiced. Anything else goes to ssh unchanged."""

from __future__ import annotations

import os
import random
import shlex
import subprocess
import sys
import uuid
from dataclasses import dataclass

from . import DEFAULT_PORT

# ssh(1) options that take an argument.
_WITH_ARG = set("BbcDEeFIiJLlmOoPpQRSWw")
# Options that mean "not an interactive login" (or "don't connect at all").
_NOT_A_LOGIN = set("NTfWOGVQ")


@dataclass
class Handoff:
    argv: list[str]


@dataclass
class Wrap:
    argv: list[str]
    host: str
    session_id: str


def parse(args: list[str]) -> tuple[list[str], str | None, list[str]]:
    """Splits ssh's arguments into (options, destination, remote command)."""
    opts: list[str] = []
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--":
            i += 1
            break
        if not a.startswith("-") or a == "-":
            break
        opts.append(a)
        # -46Av, -p2222, -p 2222: walk the cluster; the first option with an arg ends it.
        for j, ch in enumerate(a[1:], start=1):
            if ch in _WITH_ARG:
                if j == len(a) - 1:
                    i += 1
                    if i < len(args):
                        opts.append(args[i])
                break
        i += 1
    if i >= len(args):
        return opts, None, []
    return opts, args[i], args[i + 1:]


def _flags(opts: list[str]) -> set[str]:
    out: set[str] = set()
    skip = False
    for a in opts:
        if skip:
            skip = False
            continue
        if not a.startswith("-"):
            continue
        for j, ch in enumerate(a[1:], start=1):
            out.add(ch)
            if ch in _WITH_ARG:
                skip = j == len(a) - 1
                break
    return out


def resolve_with_ssh(opts: list[str], dest: str) -> dict | None:
    """What ssh would connect to, from `ssh -G`: {user, hostname, port}."""
    try:
        out = subprocess.run(["ssh", "-G", *opts, dest], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    conf = {}
    for line in out.splitlines():
        k, _, v = line.partition(" ")
        conf.setdefault(k.lower(), v.strip())
    if "hostname" not in conf:
        return None
    try:
        port = int(conf.get("port", "22"))
    except ValueError:
        return None
    return {"user": conf.get("user"), "hostname": conf["hostname"], "port": port}


def remote_command(session_id: str, remote_port: int, host: str) -> str:
    """Starts the user's login shell on the host with the session's env. The remote shell expands $SHELL."""
    env = [f"TOKENVOICE_SESSION={session_id}", f"TOKENVOICE_PORT={remote_port}", f"TOKENVOICE_HOST={host}"]
    return " ".join(["exec", "env", *(shlex.quote(e) for e in env), '"$SHELL"', "-l"])


def plan(args: list[str], hosts, *, resolve=resolve_with_ssh, interactive: bool, local_port: int = DEFAULT_PORT,
         pick_port=lambda: random.randint(20000, 60999), new_id=lambda: uuid.uuid4().hex):
    handoff = Handoff(["ssh", *args])
    opts, dest, command = parse(args)
    if dest is None or command or not interactive or _flags(opts) & _NOT_A_LOGIN:
        return handoff
    target = resolve(opts, dest)
    if not target:
        return handoff
    host = hosts.find(target.get("user"), target["hostname"], target["port"])
    if host is None:
        return handoff
    sid, rport = new_id(), pick_port()
    argv = [
        "ssh", "-t",
        "-o", "ExitOnForwardFailure=yes",
        "-R", f"127.0.0.1:{rport}:127.0.0.1:{local_port}",
        *opts, dest, remote_command(sid, rport, host),
    ]
    return Wrap(argv, host, sid)


def main(args: list[str]) -> int:
    from .client import data_dir, port
    from .hosts import Hosts

    interactive = os.isatty(sys.stdin.fileno()) and os.isatty(sys.stdout.fileno())
    p = plan(args, Hosts(data_dir() / "hosts.json"), interactive=interactive, local_port=port())
    if isinstance(p, Handoff):
        os.execvp("ssh", p.argv)
    from .wrapper import run

    return run(p.argv, session_id=p.session_id, extra_meta={"remote_host": p.host, "harness": None, "cwd": None, "branch": None})
