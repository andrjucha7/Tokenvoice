"""`tokenvoice run <cmd>`: run an agent CLI in a PTY and tell tokenvoiced when its terminal is focused.

The wrapper turns on terminal focus reporting (DECSET 1004). The terminal then sends
`ESC [ I` on focus-in and `ESC [ O` on focus-out. Those reports are taken out of the input
stream and posted to tokenvoiced. They're forwarded to the child only if the child turned
focus reporting on itself.

The child's own `?1004l` is dropped, so our reporting stays on. Reporting is turned on
again after a terminal reset (`ESC c`).

Posts never block the I/O loop: they go through a queue to a background thread, which
gives up after 300 ms.
"""

from __future__ import annotations

import os
import queue
import re
import select
import shutil
import signal
import subprocess
import sys
import threading
import uuid

from . import SESSION_ENV

FOCUS_IN = b"\x1b[I"
FOCUS_OUT = b"\x1b[O"
ENABLE = b"\x1b[?1004h"
DISABLE = b"\x1b[?1004l"
ESC_FLUSH_S = 0.05


class FocusFilter:
    """Input side: bytes from the terminal → (bytes for the child, focus events)."""

    def __init__(self):
        self.child_wants_focus = False
        self._held = b""

    def feed(self, data: bytes) -> tuple[bytes, list[bool]]:
        data = self._held + data
        self._held = b""
        out = bytearray()
        events: list[bool] = []
        i = 0
        n = len(data)
        while i < n:
            b = data[i]
            if b != 0x1B:
                j = data.find(b"\x1b", i)
                j = n if j < 0 else j
                out += data[i:j]
                i = j
                continue
            rest = data[i : i + 3]
            if rest in (FOCUS_IN, FOCUS_OUT):
                events.append(rest == FOCUS_IN)
                if self.child_wants_focus:
                    out += rest
                i += 3
            elif len(rest) < 3 and (FOCUS_IN.startswith(rest) or FOCUS_OUT.startswith(rest)):
                self._held = rest  # maybe a split report; wait for more (or flush())
                break
            else:
                out.append(b)
                i += 1
        return bytes(out), events

    def pending(self) -> bool:
        return bool(self._held)

    def flush(self) -> bytes:
        """A held ESC that wasn't followed by a report in time was a real Escape key."""
        held, self._held = self._held, b""
        return held


_PRIVATE_MODE = re.compile(rb"\x1b\[\?([0-9;]*)([hl])")


class OutputFilter:
    """Output side: child's bytes → bytes for the terminal. Tracks whether the child wants
    focus reports, and keeps 1004 enabled on the real terminal."""

    def __init__(self, focus: FocusFilter):
        self.focus = focus
        self._tail = b""

    def feed(self, data: bytes) -> bytes:
        data = self._tail + data
        self._tail = b""
        # Hold back a possibly cut-off escape sequence at the end.
        cut = data.rfind(b"\x1b")
        if cut >= 0 and len(data) - cut < 16 and not re.match(rb"\x1b(\[\?[0-9;]*[hl]|c|[^\[])", data[cut:]):
            data, self._tail = data[:cut], data[cut:]
        reset = b"\x1bc" in data
        out = _PRIVATE_MODE.sub(self._mode, data)
        if reset:
            out += ENABLE
        return out

    def flush(self) -> bytes:
        tail, self._tail = self._tail, b""
        return tail

    def _mode(self, m: re.Match) -> bytes:
        params = [p for p in m.group(1).split(b";") if p]
        if b"1004" not in params:
            return m.group(0)
        on = m.group(2) == b"h"
        self.focus.child_wants_focus = on
        if on:
            return m.group(0)
        params = [p for p in params if p != b"1004"]
        return b"\x1b[?" + b";".join(params) + b"l" if params else b""


# ---------- metadata ----------

def detect_terminal(env: dict) -> str:
    if env.get("PANE_PANEL_ID"):
        return "pane"
    prog = env.get("TERM_PROGRAM", "")
    bundle = env.get("__CFBundleIdentifier", "")
    if prog == "Apple_Terminal":
        return "terminal"
    if prog == "iTerm.app":
        return "iterm"
    if prog == "vscode":
        return "cursor" if ("todesktop" in bundle or "cursor" in bundle.lower()) else "vscode"
    return prog.lower() or "unknown"


def git_branch(cwd: str) -> str | None:
    try:
        r = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=cwd, capture_output=True, text=True, timeout=0.5
        )
    except (OSError, subprocess.SubprocessError):
        return None
    b = r.stdout.strip()
    return b if r.returncode == 0 and b and b != "HEAD" else None


def session_meta(argv: list[str], env: dict) -> dict:
    cwd = os.getcwd()
    try:
        tty = os.ttyname(sys.stdin.fileno())
    except OSError:
        tty = None
    return {
        "cwd": cwd,
        "branch": git_branch(cwd),
        "harness": os.path.basename(argv[0]),
        "terminal": detect_terminal(env),
        "tty": tty,
        "pane_id": env.get("PANE_SESSION_ID"),
        "panel_id": env.get("PANE_PANEL_ID"),
        "bundle_id": env.get("__CFBundleIdentifier"),
    }


# ---------- posting ----------

class Poster:
    """Fire-and-forget posts on a background thread, in order."""

    def __init__(self):
        from . import client

        self._client = client
        self._q: queue.Queue = queue.Queue(maxsize=256)
        threading.Thread(target=self._loop, name="poster", daemon=True).start()

    def post(self, method: str, path: str, body: dict | None = None) -> None:
        try:
            self._q.put_nowait((method, path, body))
        except queue.Full:
            pass

    def drain(self, timeout: float = 0.5) -> None:
        done = threading.Event()
        self._q.put((None, None, done))
        done.wait(timeout)

    def _loop(self):
        while True:
            method, path, body = self._q.get()
            if method is None:
                body.set()
                continue
            self._client.fire(method, path, body, timeout=0.3)


# ---------- run ----------

def run(argv: list[str], session_id: str | None = None, extra_meta: dict | None = None) -> int:
    """Runs `argv` in a PTY as one TokenVoice session. `extra_meta` overrides the detected
    meta; a None value drops that key (an ssh login has no local cwd or harness)."""
    if argv and argv[0] == "--":
        argv = argv[1:]
    if not argv:
        print("usage: tokenvoice run <command> [args…]", file=sys.stderr)
        return 2
    if shutil.which(argv[0]) is None:
        print(f"tokenvoice run: command not found: {argv[0]}", file=sys.stderr)
        return 127
    if not (os.isatty(sys.stdin.fileno()) and os.isatty(sys.stdout.fileno())):
        os.execvp(argv[0], argv)

    import fcntl
    import pty
    import termios
    import tty

    sid = session_id or uuid.uuid4().hex
    meta = session_meta(argv, dict(os.environ))
    for k, v in (extra_meta or {}).items():
        if v is None:
            meta.pop(k, None)
        else:
            meta[k] = v
    pid, master = pty.fork()
    if pid == 0:
        os.environ[SESSION_ENV] = sid
        try:
            os.execvp(argv[0], argv)
        finally:
            os._exit(127)

    poster = Poster()  # started after fork: the child of a threaded process may deadlock
    poster.post("POST", "/session", {"id": sid, **meta})
    poster.post("POST", f"/session/{sid}/focus", {"focused": True, "meta": meta})

    stdin, stdout = sys.stdin.fileno(), sys.stdout.fileno()

    def copy_winsize(*_):
        try:
            size = fcntl.ioctl(stdin, termios.TIOCGWINSZ, b"\0" * 8)
            fcntl.ioctl(master, termios.TIOCSWINSZ, size)
        except OSError:
            pass
        if _:
            try:
                os.kill(pid, signal.SIGWINCH)
            except OSError:
                pass

    copy_winsize()
    old_winch = signal.signal(signal.SIGWINCH, copy_winsize)
    saved = termios.tcgetattr(stdin)
    focus = FocusFilter()
    outf = OutputFilter(focus)
    focused = True
    status = 0
    try:
        tty.setraw(stdin)
        os.write(stdout, ENABLE)
        while True:
            try:
                ready, _, _ = select.select([stdin, master], [], [], ESC_FLUSH_S if focus.pending() else None)
            except InterruptedError:
                continue
            if not ready and focus.pending():
                os.write(master, focus.flush())
                continue
            if master in ready:
                try:
                    data = os.read(master, 65536)
                except OSError:
                    data = b""
                if not data:
                    break
                os.write(stdout, outf.feed(data))
            if stdin in ready:
                data = os.read(stdin, 65536)
                if not data:
                    break
                to_child, events = focus.feed(data)
                if to_child:
                    os.write(master, to_child)
                for ev in events:
                    if ev != focused:
                        focused = ev
                        poster.post("POST", f"/session/{sid}/focus", {"focused": ev, "meta": meta})
    finally:
        tail = outf.flush()
        if tail:
            os.write(stdout, tail)
        os.write(stdout, DISABLE)
        termios.tcsetattr(stdin, termios.TCSANOW, saved)
        signal.signal(signal.SIGWINCH, old_winch)
        poster.post("DELETE", f"/session/{sid}")
        poster.drain()
        try:
            _, st = os.waitpid(pid, 0)
            status = os.waitstatus_to_exitcode(st)
        except ChildProcessError:
            pass
        os.close(master)
    return status if status >= 0 else 128 - status
