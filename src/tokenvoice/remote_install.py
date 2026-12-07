"""Runs ON the remote host, sent by `tokenvoice remote setup` as `python3 -` over ssh.

Standalone stdlib, Python 3.8+, imports nothing from tokenvoice. The token arrives inside the
program on stdin, so it never shows up in argv, env or shell history. It prints one JSON
line: {"ok": true, ...} or {"ok": false, "error": ...}.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import sys

HOOK = "tokenvoice_hook.py"
OLD_HOOK = "claude_hook.py"  # the Claude-only hook before S5; setup replaces it
OURS = tuple("/tokenvoice/hooks/" + name for name in (HOOK, OLD_HOOK))
EVENTS = ("Stop", "UserPromptSubmit")


def _check_private(path):
    if os.path.isdir(path) and os.stat(path).st_mode & 0o022:
        raise PermissionError("%s is group- or world-writable; fix it with: chmod go-w %s" % (path, shlex.quote(path)))


def _write(path, text, mode):
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def _ours(command):
    return any(marker in str(command or "") for marker in OURS)


def _merge_settings(settings, command):
    hooks = settings.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise ValueError("hooks in ~/.claude/settings.json is not an object")
    for event in EVENTS:
        kept = []
        for entry in hooks.get(event) or []:
            if isinstance(entry, dict) and isinstance(entry.get("hooks"), list):
                inner = [h for h in entry["hooks"] if not (isinstance(h, dict) and _ours(h.get("command")))]
                if not inner:
                    continue
                entry = dict(entry, hooks=inner)
            kept.append(entry)
        kept.append({"hooks": [{"type": "command", "command": command, "timeout": 2}]})
        hooks[event] = kept
    return settings


def install_remote(home, payload, python=None):
    python = python or sys.executable or "python3"
    claude = os.path.join(home, ".claude")
    _check_private(home)
    _check_private(claude)

    settings_path = os.path.join(claude, "settings.json")
    settings = {}
    if os.path.exists(settings_path):
        with open(settings_path) as f:
            raw = f.read()
        try:
            settings = json.loads(raw) if raw.strip() else {}
        except ValueError:
            raise ValueError("~/.claude/settings.json is not valid JSON; left it alone")
        if not isinstance(settings, dict):
            raise ValueError("~/.claude/settings.json is not a JSON object; left it alone")

    data = os.path.join(home, ".local", "share", "tokenvoice")
    hooks_dir = os.path.join(data, "hooks")
    os.makedirs(hooks_dir, exist_ok=True)
    os.chmod(data, 0o700)
    hook = os.path.join(hooks_dir, HOOK)
    _write(hook, payload["hook"], 0o755)
    _write(os.path.join(data, "token"), payload["token"], 0o600)

    os.makedirs(claude, mode=0o700, exist_ok=True)
    if os.path.exists(settings_path):
        shutil.copyfile(settings_path, settings_path + ".bak")
    merged = _merge_settings(settings, "%s %s --harness claude" % (shlex.quote(python), shlex.quote(hook)))
    _write(settings_path, json.dumps(merged, indent=2) + "\n", 0o600)
    old_hook = os.path.join(hooks_dir, OLD_HOOK)
    if os.path.exists(old_hook):
        os.remove(old_hook)  # nothing runs it once the settings are merged

    pi_ext = None
    if os.path.isdir(os.path.join(home, ".pi")):
        ext_dir = os.path.join(home, ".pi", "agent", "extensions")
        os.makedirs(ext_dir, exist_ok=True)
        pi_ext = os.path.join(ext_dir, "tokenvoice.ts")
        _write(pi_ext, payload["pi_extension"], 0o644)

    return {"ok": True, "claude_settings": settings_path, "pi_extension": pi_ext, "python": python}


def _main(raw):
    try:
        res = install_remote(os.path.expanduser("~"), json.loads(raw))
    except (OSError, ValueError) as exc:
        res = {"ok": False, "error": str(exc)}
    print(json.dumps(res))
