#!/usr/bin/env python3
"""TokenVoice hook for Claude Code and Codex (D18): Stop sends the reply, UserPromptSubmit
sends a prompt.

    tokenvoice_hook.py --harness claude|codex

Both harnesses send the same payload shape (`hook_event_name`, `last_assistant_message`).
Claude mode falls back to the Claude transcript when the message is missing; Codex mode
has no fallback. Each request says which adapter version sent it (D5), so tokenvoiced can
tell an outdated copy.

Standalone stdlib script, so it runs under any python3 (3.8+) without the project's venv.
It acts inside a `tokenvoice run` session (TOKENVOICE_SESSION set), and in desktop mode
inside Claude desktop's Code tab or Codex Desktop (spike S6): there the payload's
`session_id` names the session, and every request carries `meta` so the first one
registers it. An unwrapped terminal or IDE session never speaks: its prompt posts `/unwrapped`
with the harness and where it runs, no text, so the app can say why (S27). It always exits 0,
prints nothing, and gives up on tokenvoiced after 0.5 s, so it can never block or break the
agent. The POST goes over a plain socket: urllib.request alone takes ~0.25 s to import on a
busy Mac, a quarter of the hook's 1 s budget (fitness #5, #10).
"""

import json
import os
import socket
import sys
import time
from pathlib import Path

VERSION = "hook/4"  # bump when a payload changes; tokenvoiced flags older copies (D5, D6)
HARNESSES = ("claude", "codex")
TIMEOUT_S = 0.5
TAIL_BYTES = 2_000_000
CLAUDE_DESKTOP = ("claude-desktop", "claude-desktop-3p")  # CLAUDE_CODE_ENTRYPOINT in the Code tab
APPS = {"claude": "com.anthropic.claudefordesktop", "codex": "com.openai.codex"}
CODEX_TERMINAL = ("codex-tui", "codex_cli_rs")  # the rollout's originator for the Codex CLI
IDES = ("vscode", "jetbrains", "ide")  # in an entry point or originator: an editor extension
SESSION_CHARS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_.")


def _data_dir():
    override = os.environ.get("TOKENVOICE_HOME")
    if override:
        return Path(override)
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "TokenVoice"
    return Path.home() / ".local" / "share" / "tokenvoice"  # a remote host set up by `tokenvoice remote setup`


def _branch(cwd):
    try:
        import subprocess  # only remote replies need it

        r = subprocess.run(["git", "-C", cwd, "symbolic-ref", "--short", "-q", "HEAD"],
                           capture_output=True, text=True, timeout=0.2)
        return r.stdout.strip() or None
    except Exception:
        return None


def project_meta(payload, harness):
    """Where the session runs (cwd, branch, harness): the Mac can't see a remote host's
    project, and a desktop app's session has no wrapper to say it."""
    cwd = payload.get("cwd") if isinstance(payload.get("cwd"), str) else os.getcwd()
    meta = {"cwd": cwd, "branch": _branch(cwd), "harness": harness}
    return {k: v for k, v in meta.items() if v}


def _codex_originator(path):
    """The originator on the first line of a Codex rollout (its session_meta), or None."""
    try:
        with open(path, "rb") as f:
            originator = json.loads(f.readline())["payload"]["originator"]
    except Exception:
        return None
    return originator if isinstance(originator, str) else None


def where(payload, harness):
    """Where the agent runs outside `tokenvoice run`: "desktop", "terminal", "ide", or None
    (the SDK, `codex exec`, an unreadable rollout)."""
    if harness == "claude":
        name = os.environ.get("CLAUDE_CODE_ENTRYPOINT") or "cli"
        if name in CLAUDE_DESKTOP:
            return "desktop"
        if name == "cli":
            return "terminal"
    else:
        name = _codex_originator(payload.get("transcript_path")) or ""
        if "desktop" in name.lower():
            return "desktop"
        if name in CODEX_TERMINAL:
            return "terminal"
    return "ide" if any(k in name.lower() for k in IDES) else None


def desktop_session(payload):
    """The payload's session_id, if it is safe to put in a URL path."""
    sid = payload.get("session_id")
    if isinstance(sid, str) and 0 < len(sid) <= 128 and set(sid) <= SESSION_CHARS:
        return sid
    return None


def _texts(content):
    if isinstance(content, str):
        return [content]
    if isinstance(content, list):
        return [b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text"]
    return []


def reply_from_transcript(path):
    """The assistant text after the last tool call or prompt in a Claude Code transcript."""
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - TAIL_BYTES))
            lines = f.read().decode("utf-8", "replace").splitlines()
    except (OSError, TypeError):
        return None
    parts = []
    for line in reversed(lines):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if not isinstance(e, dict):
            continue
        content = (e.get("message") or {}).get("content")
        if e.get("type") == "user":
            break  # a prompt or a tool result: the final answer starts after it
        if e.get("type") != "assistant":
            continue
        if isinstance(content, list) and any(isinstance(b, dict) and b.get("type") == "tool_use" for b in content):
            break
        parts[:0] = [t for t in _texts(content) if t.strip()]
    return "\n\n".join(parts) or None


def reply_text(payload, harness="claude"):
    text = payload.get("last_assistant_message")
    if isinstance(text, str) and text.strip():
        return text
    if harness == "claude":
        return reply_from_transcript(payload.get("transcript_path"))
    return None


def _post(path, body):
    """POST to tokenvoiced and wait for its status line, all within TIMEOUT_S."""
    deadline = time.monotonic() + TIMEOUT_S
    try:
        key = (_data_dir() / "token").read_text().strip()
        port = int(os.environ.get("TOKENVOICE_PORT") or 8765)
        data = json.dumps(body).encode()
        head = ("POST %s HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nAuthorization: Bearer %s\r\n"
                "Content-Type: application/json\r\nX-TokenVoice-Adapter: %s\r\n"
                "Content-Length: %d\r\nConnection: close\r\n\r\n"
                % (path, port, key, VERSION, len(data)))
        with socket.create_connection(("127.0.0.1", port), timeout=TIMEOUT_S) as sock:
            sock.settimeout(max(0.01, deadline - time.monotonic()))
            sock.sendall(head.encode() + data)
            while True:  # until the status line, or the server closes
                chunk = sock.recv(1024)
                if not chunk or b"\n" in chunk:
                    break
                sock.settimeout(max(0.01, deadline - time.monotonic()))
    except Exception:
        pass


def harness_from(argv):
    """`--harness NAME` (or `--harness=NAME`); without it, Claude. None for an unknown name."""
    name = "claude"
    for i, arg in enumerate(argv):
        if arg == "--harness" and i + 1 < len(argv):
            name = argv[i + 1]
        elif arg.startswith("--harness="):
            name = arg.split("=", 1)[1]
    return name if name in HARNESSES else None


def main(argv):
    harness = harness_from(argv)
    if not harness:
        return
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        return
    if not isinstance(payload, dict):
        return
    event = payload.get("hook_event_name")
    sid = os.environ.get("TOKENVOICE_SESSION")
    app = None
    if not sid:  # not wrapped: speak only for a desktop app, and say so on every request
        sid = desktop_session(payload)  # the cheap checks first: where() may read the rollout
        # Only on macOS: a remote host has no app to show the hint (and its token can't post it).
        hint = event == "UserPromptSubmit" and sys.platform == "darwin"
        place = where(payload, harness) if sid or hint else None
        if not (place == "desktop" and sid):
            if hint and place in ("terminal", "ide"):
                _post("/unwrapped", {"harness": harness, "where": place})
            return
        app = APPS[harness]

    def meta():  # built only for a request that carries it: the branch costs a git call
        if app:
            return {"app": app, **project_meta(payload, harness), "live": True}
        return project_meta(payload, harness) if os.environ.get("TOKENVOICE_HOST") else None

    if event == "UserPromptSubmit":
        # A desktop prompt carries meta, so the first prompt of a new Code tab registers it.
        _post("/session/%s/prompt" % sid, {"meta": meta()} if app else {})
    elif event == "Stop":
        text = reply_text(payload, harness)
        if text:
            body = {"text": text}
            if m := meta():
                body["meta"] = m
            _post("/session/%s/reply" % sid, body)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except Exception:
        pass
    sys.exit(0)
