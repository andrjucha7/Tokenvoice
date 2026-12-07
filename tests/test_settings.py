"""tokenvoiced's own runtime state in settings.json (D3, D8, D16)."""

import json

from tokenvoice.settings import Settings, SettingsFile


def test_no_file_gives_the_defaults(tmp_path):
    s = SettingsFile(tmp_path).load()
    assert s == Settings()
    assert (s.voice, s.speed, s.volume, s.muted, s.revoked) == (True, 1.0, 100, frozenset(), {})


def test_saved_settings_load_back(tmp_path):
    f = SettingsFile(tmp_path)
    saved = Settings(voice=False, speed=1.25, volume=70, muted=frozenset({"a"}), revoked={"b": 1000.5})
    f.save(saved)
    assert SettingsFile(tmp_path).load() == saved


def test_the_file_carries_a_schema_version_and_is_replaced_atomically(tmp_path):
    SettingsFile(tmp_path).save(Settings(volume=50))
    raw = json.loads((tmp_path / "settings.json").read_text())
    assert raw["version"] == 1 and raw["volume"] == 50
    assert [p.name for p in tmp_path.iterdir()] == ["settings.json"]  # no temp file left behind


def test_a_broken_file_gives_the_defaults_and_is_logged(tmp_path, caplog):
    (tmp_path / "settings.json").write_text("{not json")
    assert SettingsFile(tmp_path).load() == Settings()
    assert "settings.json" in caplog.text


def test_a_file_that_is_not_an_object_gives_the_defaults(tmp_path):
    (tmp_path / "settings.json").write_text("[1, 2]")
    assert SettingsFile(tmp_path).load() == Settings()


def test_each_bad_field_falls_back_alone(tmp_path, caplog):
    (tmp_path / "settings.json").write_text(json.dumps({
        "version": 1, "voice": "yes", "speed": 3.0, "volume": 70,
        "muted": ["a", 5], "revoked": {"b": 1000.0, "c": "soon"},
    }))
    s = SettingsFile(tmp_path).load()
    assert (s.voice, s.speed, s.volume) == (True, 1.0, 70)
    assert s.muted == frozenset({"a"}) and s.revoked == {"b": 1000.0}
    assert "voice" in caplog.text and "speed" in caplog.text


def test_an_unversioned_s9_file_keeps_its_values(tmp_path):
    (tmp_path / "settings.json").write_text(json.dumps({"voice": False, "muted": ["a"], "speed": 1.5, "volume": 60}))
    s = SettingsFile(tmp_path).load()
    assert (s.voice, s.speed, s.volume, s.muted, s.revoked) == (False, 1.5, 60, frozenset({"a"}), {})


def test_bad_entries_inside_muted_and_revoked_are_dropped_and_logged(tmp_path, caplog):
    (tmp_path / "settings.json").write_text(json.dumps({"muted": ["a", 5], "revoked": {"b": 1.0, "c": "soon"}}))
    s = SettingsFile(tmp_path).load()
    assert s.muted == frozenset({"a"}) and s.revoked == {"b": 1.0}
    assert "muted" in caplog.text and "revoked" in caplog.text


def test_session_voices_load_back_and_bad_entries_are_dropped(tmp_path, caplog):
    f = SettingsFile(tmp_path)
    f.save(Settings(session_voices={"a": "anna"}))
    assert SettingsFile(tmp_path).load().session_voices == {"a": "anna"}
    (tmp_path / "settings.json").write_text(json.dumps({"session_voices": {"a": "anna", "b": "nobody", "c": 5}}))
    assert SettingsFile(tmp_path).load().session_voices == {"a": "anna"}
    assert "session_voices" in caplog.text


def test_a_voice_session_saved_before_d24_is_ignored_and_dropped_on_the_next_save(tmp_path):
    """S11 saved Basic's voice session and its cooldown; D24 has no voice session."""
    (tmp_path / "settings.json").write_text(json.dumps(
        {"version": 1, "volume": 60, "voice_session": "a", "voice_session_chosen": 1000.5}))
    f = SettingsFile(tmp_path)
    s = f.load()
    assert s.volume == 60
    f.save(s)
    saved = json.loads((tmp_path / "settings.json").read_text())
    assert "voice_session" not in saved and "voice_session_chosen" not in saved
