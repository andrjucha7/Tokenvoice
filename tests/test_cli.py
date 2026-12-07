"""`tokenvoice on|off|voice|mute|unmute|speed|volume` send the right request."""

import pytest

from tokenvoice import cli


@pytest.fixture
def calls(monkeypatch):
    sent = []

    def fake_call(method, path, body=None):
        sent.append((method, path, body))
        if path == "/voice":
            return {"voice": body.get("on", True) if body else True}
        if path == "/mute":
            return {"ok": True, "session": body.get("session") or "f", "muted": body.get("muted", True)}
        if path == "/speed":
            return {"speed": body.get("value", 1.25)}
        if path == "/volume":
            return {"volume": body.get("value", 90)}
        if path == "/state":
            return {"speed": 1.5, "volume": 70}
        return {"ok": True}

    monkeypatch.setattr(cli, "call", fake_call)
    monkeypatch.delenv("TOKENVOICE_SESSION", raising=False)
    return sent


def test_on_off_and_toggle(calls, capsys):
    assert cli.main(["off"]) == 0
    assert cli.main(["on"]) == 0
    assert cli.main(["voice"]) == 0
    assert calls == [("POST", "/voice", {"on": False}), ("POST", "/voice", {"on": True}), ("POST", "/voice", {})]
    assert capsys.readouterr().out.splitlines()[0] == "voice off"


def test_mute_uses_this_terminal_session(calls, monkeypatch):
    monkeypatch.setenv("TOKENVOICE_SESSION", "s9")
    assert cli.main(["mute"]) == 0
    assert cli.main(["unmute"]) == 0
    assert calls == [("POST", "/mute", {"session": "s9", "muted": True}),
                     ("POST", "/mute", {"session": "s9", "muted": False})]


def test_mute_outside_a_wrapped_session_fails(calls, capsys):
    assert cli.main(["mute"]) == 1
    assert calls == []
    assert "tokenvoice run" in capsys.readouterr().err


def test_speed_value_and_steps(calls, capsys):
    assert cli.main(["speed", "1.5"]) == 0
    assert cli.main(["speed", "up"]) == 0
    assert cli.main(["speed", "down"]) == 0
    assert calls == [("POST", "/speed", {"value": 1.5}), ("POST", "/speed", {"step": 1}),
                     ("POST", "/speed", {"step": -1})]
    assert capsys.readouterr().out.splitlines()[0] == "speed 1.5×"


def test_volume_value_and_steps(calls, capsys):
    assert cli.main(["volume", "70"]) == 0
    assert cli.main(["volume", "up"]) == 0
    assert cli.main(["volume", "down"]) == 0
    assert calls == [("POST", "/volume", {"value": 70}), ("POST", "/volume", {"step": 1}),
                     ("POST", "/volume", {"step": -1})]
    assert capsys.readouterr().out.splitlines()[0] == "volume 70%"


def test_speed_and_volume_without_a_value_show_the_current_one(calls, capsys):
    assert cli.main(["speed"]) == 0
    assert cli.main(["volume"]) == 0
    assert capsys.readouterr().out.splitlines() == ["speed 1.5×", "volume 70%"]


def test_speed_rejects_words_it_does_not_know(calls, capsys):
    assert cli.main(["speed", "fast"]) == 1
    assert calls == []
    assert "up, down" in capsys.readouterr().err


def test_ssh_passes_option_flags_through(monkeypatch):
    import tokenvoice.ssh as ssh

    seen = []
    monkeypatch.setattr(ssh, "main", lambda args: seen.append(args) or 0)
    assert cli.main(["ssh", "-p", "2222", "-V"]) == 0
    assert seen == [["-p", "2222", "-V"]]


def test_remote_setup_takes_ssh_options_and_a_name(monkeypatch):
    import tokenvoice.remote as remote

    seen = []
    monkeypatch.setattr(remote, "main", lambda a: seen.append((a.action, a.name, a.dest)) or 0)
    assert cli.main(["remote", "setup", "-p", "2222", "--name", "vps", "switela@1.2.3.4"]) == 0
    assert seen == [("setup", "vps", ["-p", "2222", "switela@1.2.3.4"])]


def test_status_shows_the_synth(monkeypatch, capsys):
    monkeypatch.setattr(cli, "call", lambda *a, **k: {
        "focused": None, "now_playing": {}, "sessions": [],
        "synth": {"en": "ready", "de": "not loaded"}})
    assert cli.main(["status"]) == 0
    assert "synth: en ready, de not loaded" in capsys.readouterr().out.splitlines()


def test_status_says_which_harness_needs_an_update(monkeypatch, capsys):
    monkeypatch.setattr(cli, "call", lambda *a, **k: {
        "focused": None, "now_playing": {}, "sessions": [],
        "adapters": [{"harness": "claude", "adapter": "hook", "version": 1, "update_needed": True},
                     {"harness": "codex", "adapter": "hook", "version": 2, "update_needed": False}]})
    assert cli.main(["status"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert "adapters: claude hook/1 (update needed: run tokenvoice install), codex hook/2" in lines


def test_status_shows_pause_on_leave_and_config_problems(monkeypatch, capsys):
    monkeypatch.setattr(cli, "call", lambda *a, **k: {
        "focused": "a", "now_playing": {}, "sessions": [],
        "pause_on_leave": True, "config_problems": ["playback.x must be y"]})
    assert cli.main(["status"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert "current: a" in lines
    assert "pause on leave: on" in lines
    assert "config problem: playback.x must be y" in lines


# ---------- S8a: adapters per host, the model download, integrations, `tokenvoice models` ----------

def _state_with(**extra):
    st = {"focused": None, "now_playing": {}, "sessions": []}
    st.update(extra)

    def fake(method, path, body=None):
        if path == "/integrations":
            return extra.get("_integrations", {"error": "not found", "status": 404})
        return st
    return fake


def test_status_names_the_host_of_an_old_remote_hook(monkeypatch, capsys):
    monkeypatch.setattr(cli, "call", _state_with(adapters=[
        {"harness": "claude", "adapter": "hook", "version": 3, "host": "local", "update_needed": False},
        {"harness": "claude", "adapter": "hook", "version": 1, "host": "switela", "update_needed": True}]))
    assert cli.main(["status"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert ("adapters: claude hook/3, claude hook/1 on switela "
            "(update needed: run tokenvoice remote setup switela)") in lines


@pytest.mark.parametrize("models, line", [
    ({"state": "downloading", "done_bytes": 120_000_000, "total_bytes": 508_000_000, "error": None},
     "models: downloading 120/508 MB"),
    ({"state": "failed", "done_bytes": 0, "total_bytes": 508_000_000, "error": "network is unreachable"},
     "models: download failed: network is unreachable (retry: tokenvoice models)"),
    ({"state": "present", "done_bytes": 508_000_000, "total_bytes": 508_000_000, "error": None},
     "models: present"),
])
def test_status_shows_the_model_download(monkeypatch, capsys, models, line):
    monkeypatch.setattr(cli, "call", _state_with(models=models))
    assert cli.main(["status"]) == 0
    assert line in capsys.readouterr().out.splitlines()


def test_status_lists_the_integrations(monkeypatch, capsys):
    monkeypatch.setattr(cli, "call", _state_with(_integrations={"items": [
        {"item": "claude", "state": "installed", "detected": True, "version": "hook/3", "detail": ""},
        {"item": "codex", "state": "update needed", "detected": True, "version": "hook/2", "detail": ""},
        {"item": "pi", "state": "missing", "detected": False, "version": None, "detail": ""}]}))
    assert cli.main(["status"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert "integrations: claude installed, codex update needed, pi missing" in lines


def test_status_without_the_integrations_route_still_works(monkeypatch, capsys):
    monkeypatch.setattr(cli, "call", _state_with())
    assert cli.main(["status"]) == 0
    assert not any(l.startswith("integrations:") for l in capsys.readouterr().out.splitlines())


def test_models_starts_the_download(monkeypatch, capsys):
    sent = []

    def fake(method, path, body=None):
        sent.append((method, path))
        return {"started": True, "models": {"state": "downloading", "done_bytes": 0,
                                            "total_bytes": 508_000_000, "error": None}}
    monkeypatch.setattr(cli, "call", fake)
    assert cli.main(["models"]) == 0
    assert sent == [("POST", "/models/download")]
    assert "models: downloading 0/508 MB" in capsys.readouterr().out.splitlines()


def test_models_when_present_says_so(monkeypatch, capsys):
    monkeypatch.setattr(cli, "call", lambda *a, **k: {
        "started": False, "models": {"state": "present", "done_bytes": 5, "total_bytes": 5, "error": None}})
    assert cli.main(["models"]) == 0
    assert "models: present" in capsys.readouterr().out.splitlines()
