import os
import pty
import select
import sys
import time

import pytest

from tokenvoice.wrapper import (
    DISABLE,
    ENABLE,
    FOCUS_IN,
    FOCUS_OUT,
    FocusFilter,
    OutputFilter,
    detect_terminal,
)


# ---------- FocusFilter ----------

def test_strips_focus_reports():
    f = FocusFilter()
    assert f.feed(b"ab\x1b[Icd\x1b[Oe") == (b"abcde", [True, False])


def test_forwards_reports_when_child_wants_them():
    f = FocusFilter()
    f.child_wants_focus = True
    assert f.feed(b"\x1b[I") == (b"\x1b[I", [True])


@pytest.mark.parametrize("split", [1, 2])
def test_report_split_across_reads(split):
    f = FocusFilter()
    a, b = FOCUS_OUT[:split], FOCUS_OUT[split:]
    assert f.feed(b"x" + a) == (b"x", [])
    assert f.pending()
    assert f.feed(b + b"y") == (b"y", [False])


def test_every_split_point_of_a_stream():
    stream = b"hi\x1b[I\x1b[Athere\x1b[O\x1b\x1bq"
    for cut in range(len(stream) + 1):
        f = FocusFilter()
        out1, ev1 = f.feed(stream[:cut])
        out2, ev2 = f.feed(stream[cut:])
        assert out1 + out2 + f.flush() == b"hi\x1b[Athere\x1b\x1bq"
        assert ev1 + ev2 == [True, False]


def test_other_escape_sequences_pass_through():
    f = FocusFilter()
    assert f.feed(b"\x1b[A\x1b[1;5C\x1bOP") == (b"\x1b[A\x1b[1;5C\x1bOP", [])


def test_lone_escape_is_held_then_flushed():
    f = FocusFilter()
    assert f.feed(b"\x1b") == (b"", [])
    assert f.flush() == b"\x1b" and not f.pending()


# ---------- OutputFilter ----------

def test_child_enable_is_tracked_and_passed():
    f = FocusFilter()
    o = OutputFilter(f)
    assert o.feed(b"a" + ENABLE + b"b") == b"a" + ENABLE + b"b"
    assert f.child_wants_focus


def test_child_disable_is_dropped():
    f = FocusFilter()
    f.child_wants_focus = True
    o = OutputFilter(f)
    assert o.feed(b"a" + DISABLE + b"b") == b"ab"
    assert not f.child_wants_focus


def test_combined_mode_keeps_other_params():
    o = OutputFilter(FocusFilter())
    assert o.feed(b"\x1b[?1004;2004l") == b"\x1b[?2004l"
    assert o.feed(b"\x1b[?25l") == b"\x1b[?25l"


def test_disable_split_across_reads():
    o = OutputFilter(FocusFilter())
    out = b""
    for ch in [DISABLE[:4], DISABLE[4:]]:
        out += o.feed(ch)
    assert out + o.flush() == b""


def test_reset_reenables():
    o = OutputFilter(FocusFilter())
    assert o.feed(b"\x1bc") == b"\x1bc" + ENABLE


# ---------- metadata ----------

@pytest.mark.parametrize(
    "env,expected",
    [
        ({"PANE_PANEL_ID": "p1", "TERM_PROGRAM": "vscode"}, "pane"),
        ({"TERM_PROGRAM": "Apple_Terminal"}, "terminal"),
        ({"TERM_PROGRAM": "vscode", "__CFBundleIdentifier": "com.todesktop.230313mzl4w4u92"}, "cursor"),
        ({"TERM_PROGRAM": "vscode", "__CFBundleIdentifier": "com.microsoft.VSCode"}, "vscode"),
        ({}, "unknown"),
    ],
)
def test_detect_terminal(env, expected):
    assert detect_terminal(env) == expected


# ---------- PTY integration ----------

CHILD = (
    "import os, sys\n"
    "print('SID=' + os.environ.get('TOKENVOICE_SESSION', ''), flush=True)\n"
    "line = sys.stdin.readline()\n"
    "print('GOT=' + repr(line), flush=True)\n"
)


def _read_until(fd, pattern, buf=b"", timeout=10):
    """Read until `pattern` (a regex) matches the accumulated buffer."""
    import re

    end = time.time() + timeout
    while not re.search(pattern, buf):
        assert time.time() < end, buf
        r, _, _ = select.select([fd], [], [], 0.1)
        if r:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
    return buf


def test_run_in_pty(tmp_path):
    env = {**os.environ, "TOKENVOICE_HOME": str(tmp_path), "TOKENVOICE_PORT": "1", "PYTHONPATH": "src"}
    pid, fd = pty.fork()
    if pid == 0:
        os.execvpe(sys.executable, [sys.executable, "-m", "tokenvoice.cli", "run", sys.executable, "-c", CHILD], env)
    out = _read_until(fd, rb"SID=[0-9a-f]*\r?\n")
    assert ENABLE in out
    sid = out.split(b"SID=")[1].split(b"\r")[0].strip()
    assert len(sid) == 32
    os.write(fd, FOCUS_OUT + b"hello" + FOCUS_IN + b"\r")
    out = _read_until(fd, rb"GOT=.*\n")
    assert b"GOT='hello\\n'" in out
    end = time.time() + 10
    while True:  # drain until the wrapper closes the pty
        assert time.time() < end
        r, _, _ = select.select([fd], [], [], 0.1)
        if r:
            try:
                if not os.read(fd, 4096):
                    break
            except OSError:
                break
    _, st = os.waitpid(pid, 0)
    assert os.waitstatus_to_exitcode(st) == 0
    os.close(fd)
