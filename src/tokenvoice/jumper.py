"""Bring a session's terminal or desktop app to the front when its reply is clicked in the overview.

- Pane: open `pane://open?pane=<id>&panel=<id>`, which selects the exact tab.
- Terminal.app: AppleScript selects the tab whose tty matches (needs Automation permission
  the first time).
- Anything else (Cursor, VS Code, iTerm, …): activate the app by bundle id.
- A desktop session (Claude desktop, Codex Desktop): activate its `app`. The app has no
  way to select one of its sessions from outside, so this is "app" precision.

`jump(meta)` only plans and returns how precise the jump will be ("exact", "app" or "none").
The commands run on a background thread, because the conductor calls this under its lock.
"""

from __future__ import annotations

import subprocess
import threading
from urllib.parse import urlencode

TERMINAL_SELECT_TAB = """
on run argv
  set wanted to item 1 of argv
  tell application "Terminal"
    repeat with w in windows
      repeat with t in tabs of w
        if tty of t is wanted then
          set selected of t to true
          set index of w to 1
          activate
          return "ok"
        end if
      end repeat
    end repeat
  end tell
  error "no tab with tty " & wanted
end run
"""

TIMEOUT_S = 5.0


def plan(meta: dict) -> tuple[str, list[list[str]]]:
    """(precision, commands). Commands are tried in order until one succeeds."""
    cmds: list[list[str]] = []
    precision = "none"
    terminal = meta.get("terminal")
    if terminal == "pane" and meta.get("pane_id"):
        q = {"pane": meta["pane_id"]}
        if meta.get("panel_id"):
            q["panel"] = meta["panel_id"]
        cmds.append(["open", "pane://open?" + urlencode(q)])
        precision = "exact"
    elif terminal == "terminal" and meta.get("tty"):
        cmds.append(["osascript", "-e", TERMINAL_SELECT_TAB, meta["tty"]])
        precision = "exact"
    app = meta.get("bundle_id") or meta.get("app")  # a wrapper's terminal, or a desktop app (S6)
    if app:
        cmds.append(["open", "-b", app])
        precision = "exact" if precision == "exact" else "app"
    return precision, cmds


class Jumper:
    def __init__(self, run=subprocess.run, background: bool = True):
        self._run = run
        self._background = background

    def jump(self, meta: dict) -> str:
        precision, cmds = plan(meta)
        if cmds:
            if self._background:
                threading.Thread(target=self._execute, args=(cmds,), name="jump", daemon=True).start()
            else:
                self._execute(cmds)
        return precision

    def _execute(self, cmds: list[list[str]]) -> None:
        for cmd in cmds:
            try:
                r = self._run(cmd, capture_output=True, timeout=TIMEOUT_S, check=False)
            except (OSError, subprocess.SubprocessError):
                continue
            if r.returncode == 0:
                return


def default_jumper() -> Jumper:
    return Jumper()
