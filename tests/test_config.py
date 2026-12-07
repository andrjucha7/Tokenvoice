"""config: the reader for the user-authored config.toml (D3)."""

import os

import pytest

from tokenvoice import config
from tokenvoice.config import Config, ConfigWatcher


def write(path, text, mtime=None):
    path.write_text(text, encoding="utf-8")
    if mtime is not None:
        os.utime(path, (mtime, mtime))


def test_missing_file_gives_the_defaults(tmp_path):
    cfg, problems = config.load(tmp_path / "config.toml")
    assert cfg == Config() and cfg.pause_on_leave is False and problems == []


def test_reads_pause_on_leave(tmp_path):
    p = tmp_path / "config.toml"
    write(p, "[playback]\npause_on_leave = true\n")
    assert config.load(p) == (Config(pause_on_leave=True), [])


def test_the_apps_sections_and_unknown_keys_are_ignored(tmp_path):
    p = tmp_path / "config.toml"
    write(p, '[hotkeys]\ntoggle = "ctrl+alt+space"\n[tokenvoiced]\npython = "/x"\n'
             "[playback]\npause_on_leave = true\nsomething_new = 3\n[future]\nx = 1\n")
    assert config.load(p) == (Config(pause_on_leave=True), [])


@pytest.mark.parametrize("value", ['"yes"', "1", "[true]"])
def test_a_bad_value_keeps_the_default_and_reports_it(tmp_path, value):
    p = tmp_path / "config.toml"
    write(p, f"[playback]\npause_on_leave = {value}\n")
    cfg, problems = config.load(p)
    assert cfg.pause_on_leave is False
    assert problems == ["playback.pause_on_leave must be true or false"]


def test_broken_toml_gives_the_defaults_and_reports_it(tmp_path):
    p = tmp_path / "config.toml"
    write(p, "[playback\npause_on_leave = true\n")
    cfg, problems = config.load(p)
    assert cfg == Config() and len(problems) == 1 and problems[0].startswith("config.toml: ")


def test_a_file_that_is_not_utf8_gives_the_defaults_and_reports_it(tmp_path):
    p = tmp_path / "config.toml"
    p.write_bytes(b"# caf\xe9\n[playback]\npause_on_leave = true\n")  # saved as Latin-1
    cfg, problems = config.load(p)
    assert cfg == Config() and len(problems) == 1 and problems[0].startswith("config.toml: ")


def test_a_config_path_that_cannot_be_read_is_reported(tmp_path):
    p = tmp_path / "config.toml"
    p.mkdir()
    cfg, problems = config.load(p)
    assert cfg == Config() and len(problems) == 1 and problems[0].startswith("config.toml: ")


def test_playback_that_is_not_a_table_is_reported(tmp_path):
    p = tmp_path / "config.toml"
    write(p, "playback = 1\n")
    assert config.load(p) == (Config(), ["playback must be a section"])


def test_changed_reports_each_edit_once(tmp_path):
    p = tmp_path / "config.toml"
    w = ConfigWatcher(p)
    assert w.changed() is None  # still missing: nothing new
    write(p, "[playback]\npause_on_leave = true\n", mtime=100)
    assert w.changed() == (Config(pause_on_leave=True), [])
    assert w.changed() is None
    write(p, "[playback]\npause_on_leave = false\n", mtime=200)
    assert w.changed() == (Config(), [])
    p.unlink()
    assert w.changed() == (Config(), [])
    assert w.changed() is None


def test_watcher_starts_from_the_file_as_it_is(tmp_path):
    p = tmp_path / "config.toml"
    write(p, "[playback]\npause_on_leave = true\n", mtime=100)
    w = ConfigWatcher(p)
    assert w.current == (Config(pause_on_leave=True), [])
    assert w.changed() is None


# ---------- S9: [voices], [storage], and noticing a replaced file ----------

def test_reads_default_voices_and_storage_limits(tmp_path):
    p = tmp_path / "config.toml"
    write(p, '[voices]\nen = "anna"\nde = "michael"\n[storage]\nmax_mb = 50\nidle_days = 30\n')
    cfg, problems = config.load(p)
    assert problems == []
    assert cfg.voices == {"en": "anna", "de": "michael"}
    assert (cfg.max_mb, cfg.idle_days) == (50, 30)


def test_defaults_for_voices_and_storage():
    cfg = Config()
    assert cfg.voices == {} and (cfg.max_mb, cfg.idle_days) == (20, 7)


@pytest.mark.parametrize("text, problem", [
    ('[voices]\nen = "cosette"\n', 'voices.en: "cosette" isn\'t a TokenVoice voice'),
    ('[voices]\nen = 3\n', 'voices.en: "3" isn\'t a TokenVoice voice'),
    ('[voices]\nxx = "jane"\n', "voices.xx: TokenVoice doesn't speak that language"),
    ("voices = 1\n", "voices must be a section"),
])
def test_a_bad_voice_keeps_the_default_and_is_reported(tmp_path, text, problem):
    p = tmp_path / "config.toml"
    write(p, text)
    cfg, problems = config.load(p)
    assert cfg.voices == {} and problems == [problem]


@pytest.mark.parametrize("text, problem", [
    ("[storage]\nmax_mb = 2\n", "storage.max_mb must be a whole number from 5 to 1000"),
    ("[storage]\nmax_mb = true\n", "storage.max_mb must be a whole number from 5 to 1000"),
    ("[storage]\nidle_days = 0\n", "storage.idle_days must be a whole number from 1 to 365"),
    ('[storage]\nidle_days = "7"\n', "storage.idle_days must be a whole number from 1 to 365"),
    ("storage = 1\n", "storage must be a section"),
])
def test_a_bad_limit_keeps_the_default_and_is_reported(tmp_path, text, problem):
    p = tmp_path / "config.toml"
    write(p, text)
    cfg, problems = config.load(p)
    assert (cfg.max_mb, cfg.idle_days) == (20, 7) and problems == [problem]


def test_one_bad_section_keeps_the_others(tmp_path):
    p = tmp_path / "config.toml"
    write(p, '[playback]\npause_on_leave = true\n[voices]\nen = "nobody"\nde = "anna"\n[storage]\nmax_mb = 0\nidle_days = 3\n')
    cfg, problems = config.load(p)
    assert cfg.pause_on_leave is True and cfg.voices == {"de": "anna"} and cfg.idle_days == 3
    assert len(problems) == 2


def test_changed_notices_a_replaced_file_with_the_same_size_and_mtime(tmp_path):
    """An atomic write (write a temp file, rename it over) can keep size and mtime; the
    inode still differs (M1 review)."""
    p = tmp_path / "config.toml"
    write(p, "[playback]\npause_on_leave = true \n", mtime=100)
    w = ConfigWatcher(p)
    keep = tmp_path / "keep"  # hold the old inode so the new file can't reuse its number
    os.link(p, keep)
    new = tmp_path / "config.toml.tmp"
    write(new, "[playback]\npause_on_leave = false\n", mtime=100)
    assert new.stat().st_size == p.stat().st_size
    os.replace(new, p)
    assert w.changed() == (Config(), [])


def test_hosts_and_config_share_the_change_check():
    from tokenvoice import filestamp, hosts
    assert config.stamp is filestamp.stamp and hosts.stamp is filestamp.stamp


def test_every_storage_choice_is_a_value_tokenvoiced_accepts(tmp_path):
    # The main window offers these choices (through /state), so each must pass validation.
    p = tmp_path / "config.toml"
    for name, choices in (("max_mb", config.MAX_MB_CHOICES), ("idle_days", config.IDLE_DAYS_CHOICES)):
        for n in choices:
            write(p, f"[storage]\n{name} = {n}\n")
            assert config.load(p)[1] == [], (name, n)
