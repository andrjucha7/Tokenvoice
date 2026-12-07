import subprocess
import time
from types import SimpleNamespace

from tokenvoice.jumper import Jumper, plan


def test_pane_opens_exact_tab():
    precision, cmds = plan({"terminal": "pane", "pane_id": "p 1", "panel_id": "t2", "bundle_id": "com.pane.app"})
    assert precision == "exact"
    assert cmds[0] == ["open", "pane://open?pane=p+1&panel=t2"]
    assert cmds[1] == ["open", "-b", "com.pane.app"]  # fallback if the link fails


def test_terminal_selects_tab_by_tty_as_argument():
    precision, cmds = plan({"terminal": "terminal", "tty": '/dev/ttys003"; do shell script "x', "bundle_id": "com.apple.Terminal"})
    assert precision == "exact"
    assert cmds[0][:2] == ["osascript", "-e"] and cmds[0][3] == '/dev/ttys003"; do shell script "x'
    assert "ttys003" not in cmds[0][2]  # tty passed as argv, never spliced into the script


def test_other_terminals_activate_the_app():
    assert plan({"terminal": "cursor", "bundle_id": "com.todesktop.x"}) == ("app", [["open", "-b", "com.todesktop.x"]])
    assert plan({"terminal": "unknown"}) == ("none", [])


def test_a_desktop_session_brings_its_app_to_the_front():
    meta = {"app": "com.openai.codex", "harness": "codex", "cwd": "/x/a", "live": True}
    assert plan(meta) == ("app", [["open", "-b", "com.openai.codex"]])


def test_a_wrapped_session_jumps_to_its_terminal_not_its_app():
    # the wrapper never sends `app`, but if both came, the terminal is the more precise target
    meta = {"terminal": "pane", "pane_id": "p", "bundle_id": "b", "app": "com.openai.codex"}
    assert plan(meta)[1][0][0:2] == ["open", "pane://open?pane=p"]


class FakeRun:
    def __init__(self, codes):
        self.codes = list(codes)
        self.calls = []

    def __call__(self, cmd, **kw):
        self.calls.append(cmd)
        assert kw["timeout"] <= 5
        code = self.codes.pop(0)
        if code == "raise":
            raise subprocess.TimeoutExpired(cmd, 5)
        return SimpleNamespace(returncode=code)


META = {"terminal": "pane", "pane_id": "p", "bundle_id": "b"}


def test_stops_at_first_success():
    run = FakeRun([0])
    assert Jumper(run, background=False).jump(META) == "exact"
    assert len(run.calls) == 1


def test_falls_back_after_failure_or_timeout():
    for first in (1, "raise"):
        run = FakeRun([first, 0])
        Jumper(run, background=False).jump(META)
        assert run.calls[1] == ["open", "-b", "b"]


def test_background_jump_returns_immediately():
    def slow(cmd, **kw):
        time.sleep(0.5)
        return SimpleNamespace(returncode=0)

    t = time.time()
    assert Jumper(slow).jump(META) == "exact"
    assert time.time() - t < 0.1
