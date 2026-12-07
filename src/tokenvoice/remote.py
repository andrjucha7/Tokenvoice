"""`tokenvoice remote setup|forget|list`: register a VPS so its agents speak on this Mac."""

from __future__ import annotations

import json
import secrets
import subprocess
from pathlib import Path

from . import remote_install
from .integrations import HOOK, PI_EXTENSION
from .ssh import parse, resolve_with_ssh

ALIAS = "alias ssh='tokenvoice ssh'"


class SetupError(Exception):
    pass


def installer_program(payload: dict) -> str:
    """remote_install.py plus its payload, as one program for `python3 -`."""
    source = Path(remote_install.__file__).read_text()
    return f"{source}\n\nPAYLOAD = {json.dumps(json.dumps(payload))}\n_main(PAYLOAD)\n"


def run_ssh(argv: list[str], stdin: str) -> tuple[int, str, str]:
    r = subprocess.run(argv, input=stdin, capture_output=True, text=True, timeout=120)
    return r.returncode, r.stdout, r.stderr


def setup(args: list[str], name: str | None, hosts, *, run_ssh=run_ssh, resolve=resolve_with_ssh) -> dict:
    """Installs the hook and a fresh token on the host, then registers it here.
    `args` are ssh's arguments ending in the destination, e.g. ["-p", "2222", "me@1.2.3.4"]."""
    opts, dest, command = parse(args)
    if dest is None or command:
        raise SetupError("give the ssh destination, e.g. tokenvoice remote setup switela@203.0.113.7")
    target = resolve(opts, dest)
    if not target:
        raise SetupError(f"ssh can't resolve {dest}")
    name = name or target.get("user") or target["hostname"]
    token = secrets.token_urlsafe(32)
    program = installer_program({
        "token": token,
        "hook": HOOK.read_text(),
        "pi_extension": PI_EXTENSION.read_text(),
    })
    code, out, err = run_ssh(["ssh", "-T", *opts, dest, "python3 -"], program)
    if code == 127 or "python3: command not found" in err or "python3: not found" in err:
        raise SetupError(f"python3 is missing on {dest}; install it (e.g. sudo apt install python3) and rerun")
    lines = out.strip().splitlines()
    try:
        res = json.loads(lines[-1]) if lines else None
    except ValueError:
        res = None
    if not isinstance(res, dict):
        raise SetupError((err.strip() or out.strip() or f"ssh exited with {code}").splitlines()[-1])
    if not res.get("ok"):
        raise SetupError(str(res.get("error")))
    try:
        hosts.add(name, target, token=token)
    except ValueError as exc:
        raise SetupError(f"{exc}; pick one with --name") from exc
    return {**res, "name": name, "target": target}


def has_ssh_alias(zshrc: Path) -> bool:
    try:
        return ALIAS in zshrc.read_text()
    except OSError:
        return False


def add_ssh_alias(zshrc: Path) -> None:
    if has_ssh_alias(zshrc):
        return
    text = zshrc.read_text() if zshrc.exists() else ""
    sep = "" if not text or text.endswith("\n") else "\n"
    zshrc.write_text(f"{text}{sep}\n# TokenVoice: agents on registered remote hosts speak on this Mac\n{ALIAS}\n")


def main(argv) -> int:
    """argv is the parsed argparse namespace for `tokenvoice remote …`."""
    from .client import data_dir
    from .hosts import Hosts

    hosts = Hosts(data_dir() / "hosts.json")
    if argv.action == "list":
        names = hosts.names()
        print("\n".join(names) if names else "no remote hosts registered")
        return 0
    if argv.action == "forget":
        if hosts.forget(argv.host):
            print(f"Forgot {argv.host}: its token no longer works. (The hook stays on the host and goes quiet.)")
            return 0
        print(f"no remote host called {argv.host}")
        return 1

    print(f"Setting up {argv.dest[-1] if argv.dest else '?'} over ssh…")
    try:
        res = setup(argv.dest, argv.name, hosts)
    except SetupError as exc:
        print(f"tokenvoice remote setup: {exc}")
        return 1
    print(f"Installed the Claude Code hook and merged it into {res.get('claude_settings')} (old copy in .bak).")
    print(f"Installed the Pi extension: {res['pi_extension']}" if res.get("pi_extension")
          else "Pi not found on the host (~/.pi missing): skipped the Pi extension.")
    print(f"Registered {res['name']}. Its replies show as '… · {res['name']}' in the overview.")

    zshrc = Path.home() / ".zshrc"
    if not has_ssh_alias(zshrc):
        try:
            answer = input(f"Add {ALIAS} to ~/.zshrc so plain `ssh` picks this up? [Y/n] ").strip().lower()
        except EOFError:
            answer = "n"
        if answer in ("", "y", "yes"):
            add_ssh_alias(zshrc)
            print("Added. Open a new terminal (or `source ~/.zshrc`).")
        else:
            print(f"Skipped. Use `tokenvoice ssh {argv.dest[-1]}` to connect.")
    print(f"Connect with ssh as usual, then start claude or pi on {res['name']}.")
    return 0
