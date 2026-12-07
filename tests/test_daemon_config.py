"""tokenvoiced hands config.toml to the conductor at start and on every tick after an edit."""

import os

from tokenvoice.config import ConfigWatcher
from tokenvoice.daemon import start_config, tick
from test_conductor import World


def write(path, text, mtime):
    path.write_text(text, encoding="utf-8")
    os.utime(path, (mtime, mtime))


def test_the_config_at_start_reaches_the_conductor(tmp_path):
    p = tmp_path / "config.toml"
    write(p, "[playback]\npause_on_leave = true\n", 100)
    w = World(tmp_path)
    start_config(w.c, ConfigWatcher(p), now=0.0)
    assert w.c.state()["pause_on_leave"] is True


def test_an_edit_reaches_the_conductor_on_the_next_tick(tmp_path):
    p = tmp_path / "config.toml"
    w = World(tmp_path)
    watcher = ConfigWatcher(p)
    start_config(w.c, watcher, now=0.0)
    assert w.c.state()["pause_on_leave"] is False
    write(p, "[playback]\npause_on_leave = true\n", 100)
    tick(w.c, watcher, now=1.0)
    assert w.c.state()["pause_on_leave"] is True
    write(p, "[playback]\npause_on_leave = 1\n", 200)
    tick(w.c, watcher, now=2.0)
    st = w.c.state()
    assert st["pause_on_leave"] is False
    assert st["config_problems"] == ["playback.pause_on_leave must be true or false"]


def test_the_daemon_has_no_entitlement_wiring():
    """S32 (D24): no license code is left: no signing keys, no dev keys, no Mac ID for an account."""
    import inspect

    from tokenvoice import daemon

    for gone in ("public_keys", "make_entitlement", "hardware_uuid"):
        assert not hasattr(daemon, gone), gone
    assert "_dev_keys" not in inspect.getsource(daemon) and "entitlement" not in inspect.getsource(daemon)
