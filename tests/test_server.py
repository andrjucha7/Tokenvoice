import json
import os
import stat
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from tokenvoice import client
from tokenvoice.conductor import Conductor
from tokenvoice.player import ManualOut, Player
from tokenvoice.integrations import Bundle, Integrations
from tokenvoice.models import Downloader, Models
from tokenvoice.server import make_server
from tokenvoice.store import Store
from tokenvoice.settings import SettingsFile
from tokenvoice.synth import ToneSynth

TOKEN = "t0ken"


@pytest.fixture
def srv(tmp_path):
    player = Player(ToneSynth(), ManualOut())
    conductor = Conductor(player, Store(tmp_path), SettingsFile(tmp_path))
    httpd = make_server(conductor, TOKEN, 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd
    httpd.shutdown()
    httpd.server_close()


def req(httpd, method, path, body=None, token=TOKEN, adapter=None):
    port = httpd.server_address[1]
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json"}
    if adapter:
        headers["X-TokenVoice-Adapter"] = adapter
    if token:
        headers["Authorization"] = f"Bearer {token}"
    r = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(r, timeout=2) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def test_binds_loopback_only(srv):
    assert srv.server_address[0] == "127.0.0.1"


@pytest.mark.parametrize("path,method", [("/state", "GET"), ("/command", "POST"), ("/session", "POST"), ("/session/a", "DELETE"),
                                              ("/voice", "POST"), ("/mute", "POST"),
                                              ("/speed", "POST"), ("/volume", "POST"), ("/focus/app", "POST")])
def test_every_route_needs_token(srv, path, method):
    assert req(srv, method, path, {}, token=None)[0] == 401
    assert req(srv, method, path, {}, token="wrong")[0] == 401


def test_session_reply_flow(srv):
    assert req(srv, "POST", "/session", {"id": "a", "cwd": "/x/PA", "harness": "claude"})[0] == 200
    assert req(srv, "POST", "/session/a/focus", {"focused": True})[0] == 200
    code, res = req(srv, "POST", "/session/a/reply", {"text": "Hello there."})
    assert code == 200 and res["spoken"]
    code, st = req(srv, "GET", "/state")
    assert st["focused"] == "a" and st["now_playing"]["reply_id"] == res["reply_id"]
    assert st["sessions"][0]["label"] == "PA · Claude"
    assert req(srv, "POST", "/command", {"action": "pause"})[1] == {"ok": True}
    assert req(srv, "POST", f"/open/{res['reply_id']}")[1]["ok"]
    assert req(srv, "POST", "/session/a/prompt")[0] == 200
    assert req(srv, "DELETE", "/session/a")[0] == 200


def test_bad_requests(srv):
    assert req(srv, "POST", "/command", {"action": "explode"})[0] == 400
    assert req(srv, "POST", "/session", {})[0] == 400
    assert req(srv, "POST", "/session/a/reply", {"text": 3})[0] == 400
    assert req(srv, "GET", "/nope")[0] == 404
    assert req(srv, "GET", "/session/a/reply")[0] == 405


CLAUDE_APP = "com.anthropic.claudefordesktop"
DESKTOP = {"app": CLAUDE_APP, "cwd": "/x/PD", "harness": "claude", "live": True}


def test_a_desktop_prompt_with_meta_registers_its_session(srv):
    assert req(srv, "POST", "/session/d1/prompt", {"meta": DESKTOP})[0] == 200
    [s] = req(srv, "GET", "/state")[1]["sessions"]
    assert s["id"] == "d1" and s["label"] == "PD · Claude · Claude desktop"


@pytest.mark.parametrize("meta", ["Claude", 7, ["app"]])
def test_a_prompt_whose_meta_is_not_an_object_registers_nothing(srv, meta):
    assert req(srv, "POST", "/session/d1/prompt", {"meta": meta})[0] == 200
    assert req(srv, "GET", "/state")[1]["sessions"] == []


def test_focus_app_makes_that_apps_session_current(srv):
    req(srv, "POST", "/session/d1/prompt", {"meta": DESKTOP})
    assert req(srv, "GET", "/state")[1]["focused"] is None
    assert req(srv, "POST", "/focus/app", {"bundle_id": CLAUDE_APP})[0] == 200
    assert req(srv, "GET", "/state")[1]["focused"] == "d1"
    assert req(srv, "POST", "/focus/app", {"bundle_id": "com.apple.Terminal"})[0] == 200
    assert req(srv, "GET", "/state")[1]["focused"] == "d1"  # without pause_on_leave it stays


@pytest.mark.parametrize("body", [{}, {"bundle_id": ""}, {"bundle_id": 7}, {"bundle_id": None}])
def test_focus_app_needs_a_bundle_id(srv, body):
    assert req(srv, "POST", "/focus/app", body)[0] == 400


def test_focus_app_is_post_only(srv):
    assert req(srv, "GET", "/focus/app")[0] == 405


def test_invalid_json(srv):
    port = srv.server_address[1]
    r = urllib.request.Request(
        f"http://127.0.0.1:{port}/command", data=b"{nope", method="POST", headers={"Authorization": f"Bearer {TOKEN}"}
    )
    with pytest.raises(urllib.error.HTTPError) as exc:
        urllib.request.urlopen(r, timeout=2)
    assert exc.value.code == 400


def test_token_file_is_private(tmp_path, monkeypatch):
    monkeypatch.setenv("TOKENVOICE_HOME", str(tmp_path / "home"))
    tok = client.ensure_token()
    assert client.ensure_token() == tok
    mode = stat.S_IMODE(os.stat(client.token_path()).st_mode)
    assert mode == 0o600


def test_client_fire_never_raises(tmp_path, monkeypatch):
    monkeypatch.setenv("TOKENVOICE_HOME", str(tmp_path))
    monkeypatch.setenv("TOKENVOICE_PORT", "1")
    client.ensure_token()
    t = time.time()
    assert client.fire("POST", "/session/a/prompt") is False
    assert time.time() - t < 1.0


def test_client_talks_to_server(srv, tmp_path, monkeypatch):
    monkeypatch.setenv("TOKENVOICE_HOME", str(tmp_path / "h"))
    monkeypatch.setenv("TOKENVOICE_PORT", str(srv.server_address[1]))
    (tmp_path / "h").mkdir()
    (tmp_path / "h" / "token").write_text(TOKEN)
    assert client.call("GET", "/health") == {"ok": True}
    assert client.call("POST", "/command", {"action": "nope"})["status"] == 400


def test_voice_and_mute_routes(srv):
    assert req(srv, "POST", "/voice", {"on": False}) == (200, {"voice": False})
    assert req(srv, "POST", "/voice", {}) == (200, {"voice": True})  # toggle
    assert req(srv, "GET", "/state")[1]["voice"] is True
    req(srv, "POST", "/session", {"id": "a"})
    assert req(srv, "POST", "/mute", {"session": "a", "muted": True}) == (200, {"ok": True, "session": "a", "muted": True})
    assert req(srv, "POST", "/mute", {"muted": True})[1] == {"ok": False, "reason": "no focused session"}
    assert req(srv, "POST", "/voice", {"on": "yes"})[0] == 400
    assert req(srv, "POST", "/mute", {"muted": 1})[0] == 400
    assert req(srv, "GET", "/voice")[0] == 405


def test_speed_and_volume_routes(srv):
    assert req(srv, "POST", "/speed", {"value": 1.5}) == (200, {"speed": 1.5})
    assert req(srv, "POST", "/speed", {"step": -1}) == (200, {"speed": 1.25})
    assert req(srv, "POST", "/volume", {"value": 70}) == (200, {"volume": 70})
    assert req(srv, "POST", "/volume", {"step": 1}) == (200, {"volume": 80})
    st = req(srv, "GET", "/state")[1]
    assert (st["speed"], st["volume"]) == (1.25, 80)
    code, body = req(srv, "POST", "/speed", {"value": 1.3})
    assert code == 400 and "0.75" in body["error"]
    assert req(srv, "POST", "/volume", {"value": 75})[0] == 400
    assert req(srv, "POST", "/speed", {"value": "fast"})[0] == 400
    assert req(srv, "POST", "/speed", {"value": True})[0] == 400
    assert req(srv, "POST", "/volume", {"step": 2})[0] == 400
    assert req(srv, "POST", "/speed", {})[0] == 400  # neither value nor step
    assert req(srv, "GET", "/speed")[0] == 405


# ---------- adapter versions (D5, D6) ----------

def adapters(httpd):
    return req(httpd, "GET", "/state")[1]["adapters"]


def test_state_lists_no_adapters_before_any_reply(srv):
    assert adapters(srv) == []


def test_state_reports_each_harness_adapter_version(srv):
    req(srv, "POST", "/session", {"id": "a", "harness": "codex"})
    req(srv, "POST", "/session", {"id": "b", "harness": "claude"})
    req(srv, "POST", "/session", {"id": "c", "harness": "pi"})
    assert req(srv, "POST", "/session/a/reply", {"text": "Hi."}, adapter="hook/4")[0] == 200
    assert req(srv, "POST", "/session/b/prompt", {})[0] == 200  # claude_hook.py sends no header
    assert req(srv, "POST", "/session/c/prompt", {}, adapter="pi/2")[0] == 200
    assert adapters(srv) == [
        {"harness": "claude", "adapter": "hook", "version": 1, "update_needed": True, "host": "local"},
        {"harness": "codex", "adapter": "hook", "version": 4, "update_needed": False, "host": "local"},
        {"harness": "pi", "adapter": "pi", "version": 2, "update_needed": False, "host": "local"},
    ]


def test_the_last_version_seen_wins(srv):
    req(srv, "POST", "/session", {"id": "b", "harness": "claude"})
    req(srv, "POST", "/session/b/prompt", {})
    req(srv, "POST", "/session/b/reply", {"text": "Hi."}, adapter="hook/4")
    assert adapters(srv) == [{"harness": "claude", "adapter": "hook", "version": 4, "update_needed": False, "host": "local"}]


@pytest.mark.parametrize("header", ["hook", "hook/x", "/2", "hook/2/3", "h" * 300 + "/2"])
def test_a_garbled_header_counts_as_no_header(srv, header):
    req(srv, "POST", "/session", {"id": "b", "harness": "claude"})
    assert req(srv, "POST", "/session/b/prompt", {}, adapter=header)[0] == 200
    assert adapters(srv) == [{"harness": "claude", "adapter": "hook", "version": 1, "update_needed": True, "host": "local"}]


def test_a_newer_or_unknown_adapter_needs_no_update(srv):
    req(srv, "POST", "/session", {"id": "a", "harness": "aider"})
    req(srv, "POST", "/session/a/prompt", {}, adapter="aider/1")
    req(srv, "POST", "/session", {"id": "b", "harness": "claude"})
    req(srv, "POST", "/session/b/prompt", {}, adapter="hook/4")
    assert [(a["harness"], a["update_needed"]) for a in adapters(srv)] == [("aider", False), ("claude", False)]


def test_without_a_harness_the_adapter_names_the_entry(srv):
    req(srv, "POST", "/session", {"id": "a"})
    req(srv, "POST", "/session/a/prompt", {}, adapter="pi/1")
    req(srv, "POST", "/session/a/prompt", {})  # no header and no harness: nothing to say
    assert adapters(srv) == [{"harness": "pi", "adapter": "pi", "version": 1, "update_needed": True, "host": "local"}]


def test_only_adapter_posts_are_counted(srv):
    req(srv, "POST", "/session", {"id": "a", "harness": "claude"}, adapter="hook/1")
    req(srv, "POST", "/session/a/focus", {"focused": True}, adapter="hook/1")
    req(srv, "POST", "/command", {"action": "pause"}, adapter="hook/1")
    req(srv, "POST", "/session/zz/prompt", {}, adapter="hook/1")  # a session tokenvoiced never saw
    assert adapters(srv) == []


# ---------- S8a: the model download and the Integrations section's routes (D17) ----------

@pytest.fixture
def world(tmp_path):
    """tokenvoiced with a model download behind a FakeFetcher and integrations on a temp home."""
    from test_models import FakeFetcher, catalog

    cat, blobs = catalog()
    gate = threading.Event()

    class Gated(FakeFetcher):
        def get(self, *a, **k):
            gate.wait(5)
            return super().get(*a, **k)

    fetcher = Gated(blobs, down=True)
    downloader = Downloader(Models(tmp_path / "models", fetcher, catalog=cat))
    home = tmp_path / "home"
    for d in (".claude", ".codex", ".pi"):
        (home / d).mkdir(parents=True)
    cli = tmp_path / "venv" / "bin" / "tokenvoice"
    cli.parent.mkdir(parents=True)
    cli.write_text("#!/bin/sh\n")
    from tokenvoice import integrations

    ig = Integrations(home, tmp_path / "data", Bundle(integrations.HOOK, integrations.PI_EXTENSION, cli, Path(sys.executable)),
                      shell="/bin/zsh", path_env="/usr/bin")
    player = Player(ToneSynth(), ManualOut())
    conductor = Conductor(player, Store(tmp_path), SettingsFile(tmp_path))
    httpd = make_server(conductor, TOKEN, 0, downloader=downloader, integrations=ig)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield {"httpd": httpd, "fetcher": fetcher, "gate": gate, "downloader": downloader, "ig": ig, "home": home,
           "player": player, "conductor": conductor}
    gate.set()
    httpd.shutdown()
    httpd.server_close()


def models(httpd):
    return req(httpd, "GET", "/state")[1]["models"]


def test_state_shows_the_download_failing_then_a_retry_finishing(world):
    httpd, d = world["httpd"], world["downloader"]
    m = models(httpd)
    assert {k: m[k] for k in ("state", "done_bytes", "total_bytes", "error")} == \
        {"state": "missing", "done_bytes": 0, "total_bytes": d.models.total_bytes(["en"]), "error": None}
    world["gate"].set()
    assert req(httpd, "POST", "/models/download")[1]["started"] is True
    d.join(5)
    m = models(httpd)
    assert m["state"] == "failed" and "unreachable" in m["error"]
    world["fetcher"].down = False
    world["gate"].clear()
    code, res = req(httpd, "POST", "/models/download")
    assert code == 200 and res["started"] is True and res["models"]["state"] == "downloading"
    assert req(httpd, "POST", "/models/download")[1]["started"] is False  # a running download is left alone
    world["gate"].set()
    d.join(5)
    m = models(httpd)
    assert m["state"] == "present" and m["done_bytes"] == m["total_bytes"] > 0 and m["error"] is None


def test_done_bytes_rise_while_the_download_runs(world):
    httpd, d = world["httpd"], world["downloader"]
    world["fetcher"].down = False
    seen = []
    first = d.models.catalog["en"].files[0]

    class Step:  # let one file through at a time and look at /state in between
        def __init__(self, inner):
            self.inner = inner

        def get(self, url, dest, offset, on_bytes=None):
            status = self.inner.get(url, dest, offset, on_bytes)
            seen.append(models(httpd)["done_bytes"])
            return status

    d.models.fetcher = Step(world["fetcher"])
    world["gate"].set()
    req(httpd, "POST", "/models/download")
    d.join(5)
    assert seen[0] >= first.size and seen == sorted(seen) and seen[-1] < models(httpd)["total_bytes"] + 1


# ---------- S20: one language at a time ----------

def _files(d, *langs):
    return {d.models.catalog[x].url(f) for x in langs for f in d.models.catalog[x].files}


def test_download_fetches_the_languages_asked_for_and_the_required_ones(world):
    httpd, d = world["httpd"], world["downloader"]
    world["fetcher"].down = False
    world["gate"].set()
    code, res = req(httpd, "POST", "/models/download", {"langs": ["de"]})
    assert code == 200 and res["started"] is True
    d.join(5)
    langs = models(httpd)["languages"]
    assert langs["de"]["state"] == "present" and langs["en"]["state"] == "present"  # English is required (S25)
    assert {url for url, _ in world["fetcher"].calls} == _files(d, "en", "de")


def test_download_of_no_languages_fetches_just_the_required_ones(world):
    httpd, d = world["httpd"], world["downloader"]
    world["fetcher"].down = False
    world["gate"].set()
    code, res = req(httpd, "POST", "/models/download", {"langs": []})
    assert code == 200 and res["started"] is True
    d.join(5)
    assert models(httpd)["languages"]["de"]["state"] == "missing"
    assert {url for url, _ in world["fetcher"].calls} == _files(d, "en")


@pytest.mark.parametrize("body", [{"langs": ["xx"]}, {"langs": "de"}, {"langs": [3]}])
def test_download_refuses_an_unknown_language(world, body):
    code, res = req(world["httpd"], "POST", "/models/download", body)
    assert code == 400 and res["error"]


def test_remove_deletes_a_language_but_not_english(world):
    httpd, d = world["httpd"], world["downloader"]
    _voices_ready(world)
    code, res = req(httpd, "POST", "/models/remove", {"lang": "de"})
    assert code == 200 and res["models"]["languages"]["de"]["state"] == "missing"
    assert not d.models.started("de") and d.models.present("en")
    code, res = req(httpd, "POST", "/models/remove", {"lang": "en"})
    assert code == 409 and "English" in res["error"]
    assert req(httpd, "POST", "/models/remove", {"lang": "xx"})[0] == 400
    assert req(httpd, "POST", "/models/remove", {})[0] == 400
    assert req(httpd, "GET", "/models/remove")[0] == 405


def test_removing_a_language_stops_the_reply_playing_in_it(world):
    from tokenvoice.conductor import Focus, Reply, SessionStarted

    httpd, c, player = world["httpd"], world["conductor"], world["player"]
    _voices_ready(world)
    c.handle(SessionStarted("a", {"cwd": "/x/a", "harness": "claude", "terminal": "pane"}), time.time())
    c.handle(Focus("a", True), time.time())
    r = c.handle(Reply("a", "Das ist eine deutsche Antwort, und sie ist lang genug für die Erkennung der Sprache. " * 10),
                 time.time())
    assert r["spoken"] and player.loaded() == r["reply_id"]
    assert req(httpd, "POST", "/models/remove", {"lang": "de"})[0] == 200
    assert player.loaded() is None


def test_remove_refuses_a_language_that_is_downloading(world):
    httpd = world["httpd"]
    world["fetcher"].down = False
    req(httpd, "POST", "/models/download", {"langs": ["de"]})  # held at the gate
    code, res = req(httpd, "POST", "/models/remove", {"lang": "de"})
    assert code == 409 and "downloading" in res["error"]


def test_speak_test_needs_its_language_downloaded(world):
    httpd = world["httpd"]
    world["fetcher"].down = False
    world["gate"].set()
    req(httpd, "POST", "/models/download", {"langs": ["en"]})
    world["downloader"].join(5)
    assert req(httpd, "POST", "/speak/test")[0] == 200
    code, res = req(httpd, "POST", "/speak/test", {"lang": "de"})
    assert code == 409 and "German" in res["error"]


def test_the_routes_are_absent_without_a_downloader_or_integrations(srv):
    assert req(srv, "GET", "/state")[1]["models"] is None
    assert req(srv, "POST", "/models/download")[0] == 404
    assert req(srv, "POST", "/models/remove", {"lang": "de"})[0] == 404
    assert req(srv, "GET", "/integrations")[0] == 404


def test_get_integrations_returns_status(world):
    code, res = req(world["httpd"], "GET", "/integrations")
    assert code == 200
    assert [i["item"] for i in res["items"]] == ["claude", "codex", "pi", "aliases", "path"]
    assert {i["state"] for i in res["items"]} == {"missing"}
    assert res["items"] == [s.to_json() for s in world["ig"].status()]


def test_install_and_uninstall_routes_do_what_the_cli_does(world):
    httpd, ig, home = world["httpd"], world["ig"], world["home"]
    code, res = req(httpd, "POST", "/integrations/install", {"items": ["claude", "pi"]})
    assert code == 200 and not res["skipped"]
    assert {c["file"] for c in res["changed"]} >= {str(home / ".claude/settings.json"), str(ig.pi_path)}
    st = {i["item"]: i["state"] for i in res["items"]}
    assert st == {"claude": "installed", "codex": "missing", "pi": "installed", "aliases": "missing", "path": "missing"}
    code, res = req(httpd, "POST", "/integrations/uninstall", {"items": ["pi"]})
    assert code == 200
    assert {i["item"]: i["state"] for i in res["items"]}["pi"] == "missing"
    assert not ig.pi_path.exists() and ig.hook_copy.exists()


def test_install_route_reports_rc(world):
    # S26: the Done page names the file to `source` when setup just added the aliases.
    httpd = world["httpd"]
    assert req(httpd, "POST", "/integrations/install", {"items": ["claude"]})[1]["rc"] is None
    code, res = req(httpd, "POST", "/integrations/install", {"items": ["aliases"]})
    assert code == 200 and res["rc"] == "~/.zshrc"


@pytest.mark.parametrize("body", [{}, {"items": []}, {"items": "claude"}, {"items": [1]}, {"items": ["vim"]}])
def test_install_needs_known_items(world, body):
    assert req(world["httpd"], "POST", "/integrations/install", body)[0] == 400


@pytest.mark.parametrize("body", [{"items": "claude"}, {"items": [1]}, {"items": ["vim"]},
                                  {"items": ""}, {"items": 0}, {"items": {}}, {"items": False},
                                  {"items": []}, {"items": None}])
def test_uninstall_needs_known_items_if_it_names_any(world, body):
    assert req(world["httpd"], "POST", "/integrations/uninstall", body)[0] == 400


@pytest.mark.parametrize("body", [{}, None])
def test_uninstall_without_items_removes_everything(world, body):
    # "Uninstall all…" in the menu and in Settings (S8b). Only a missing `items` means
    # everything: an empty selection from a client bug must not remove every integration.
    httpd, ig = world["httpd"], world["ig"]
    req(httpd, "POST", "/integrations/install", {"items": ["claude", "pi", "aliases"]})
    code, res = req(httpd, "POST", "/integrations/uninstall", body)
    assert code == 200 and res["changed"]
    assert {i["state"] for i in res["items"]} == {"missing"}
    assert not ig.manifest_path.exists()


def test_a_stopped_install_is_reported(world):
    (world["home"] / ".claude/settings.json").write_text("{not json")
    code, res = req(world["httpd"], "POST", "/integrations/install", {"items": ["claude"]})
    assert code == 409 and "settings.json" in res["error"]


@pytest.mark.parametrize("path,method", [("/integrations", "GET"), ("/integrations/install", "POST"),
                                         ("/integrations/uninstall", "POST"), ("/models/download", "POST"),
                                         ("/models/remove", "POST")])
def test_the_new_routes_need_the_token(world, path, method):
    assert req(world["httpd"], method, path, {"items": ["pi"]}, token=None)[0] == 401


# ---------- S8b: the onboarding's test sentence ----------

def test_speak_test_plays_outside_every_session(world):
    httpd = world["httpd"]
    world["fetcher"].down = False
    world["gate"].set()
    req(httpd, "POST", "/models/download")
    world["downloader"].join(5)
    code, res = req(httpd, "POST", "/speak/test")
    assert code == 200 and res == {"ok": True, "reply_id": "speak-test"}
    st = req(httpd, "GET", "/state")[1]
    assert st["sessions"] == [] and st["now_playing"]["reply_id"] == "speak-test"
    assert st["now_playing"]["session_id"] is None


def test_speak_test_needs_the_voices(world):
    code, res = req(world["httpd"], "POST", "/speak/test")
    assert code == 409 and "voices" in res["error"]


def test_speak_test_needs_the_token(world):
    assert req(world["httpd"], "DELETE", "/speak/test")[0] == 405
    assert req(world["httpd"], "POST", "/speak/test", token=None)[0] == 401
    assert req(world["httpd"], "GET", "/speak/test", token=None)[0] == 401


def test_speak_test_timeline_is_404_until_the_sentence_is_loaded(world):
    assert req(world["httpd"], "GET", "/speak/test")[0] == 404


def test_speak_test_timeline_once_loaded(world):
    httpd = world["httpd"]
    world["fetcher"].down = False
    world["gate"].set()
    req(httpd, "POST", "/models/download")
    world["downloader"].join(5)
    req(httpd, "POST", "/speak/test")
    code, t = req(httpd, "GET", "/speak/test")
    assert code == 200 and t["reply_id"] == "speak-test" and t["step_s"] > 0
    assert {"levels", "sentences", "done", "length_s"} <= set(t)


# ---------- S9: the test sentence in a chosen language and voice ----------

def _voices_ready(world):
    world["fetcher"].down = False
    world["gate"].set()
    req(world["httpd"], "POST", "/models/download", {"langs": ["en", "de"]})
    world["downloader"].join(5)


def test_speak_test_plays_the_chosen_language_and_voice(world):
    _voices_ready(world)
    code, res = req(world["httpd"], "POST", "/speak/test", {"lang": "de", "voice": "michael"})
    assert code == 200 and res["reply_id"] == "speak-test"
    t = req(world["httpd"], "GET", "/speak/test")[1]
    assert " ".join(s["text"] for s in t["sentences"]).startswith("Hallo")


@pytest.mark.parametrize("body", [{"lang": "xx"}, {"lang": 3}, {"voice": "cosette"}, {"voice": ["jane"]},
                                  {"lang": "en", "voice": "nobody"}])
def test_speak_test_refuses_an_unknown_language_or_voice(world, body):
    _voices_ready(world)
    code, res = req(world["httpd"], "POST", "/speak/test", body)
    assert code == 400 and res["error"]


def test_dismiss_revoke_and_undo_routes(srv):
    req(srv, "POST", "/session", {"id": "a", "cwd": "/x/PA", "harness": "claude"})
    req(srv, "POST", "/session", {"id": "b", "cwd": "/x/PB", "harness": "claude"})
    assert req(srv, "POST", "/session/a/dismiss") == (200, {"ok": True, "session": "a"})
    code, res = req(srv, "POST", "/session/b/revoke")
    assert code == 200 and res["ok"] and res["session"] == "b"
    st = req(srv, "GET", "/state")[1]
    assert st["sessions"] == [] and st["revoking"] == [{"id": "b", "label": "PB · Claude", "until": res["until"]}]
    assert req(srv, "POST", "/session/b/undo") == (200, {"ok": True, "session": "b"})
    assert [s["id"] for s in req(srv, "GET", "/state")[1]["sessions"]] == ["b"]
    assert req(srv, "POST", "/session/b/undo")[1] == {"ok": False, "reason": "nothing to undo"}
    assert req(srv, "POST", "/session/nope/revoke")[1] == {"ok": False, "reason": "unknown session"}
    assert req(srv, "POST", "/session/nope/dismiss")[1] == {"ok": False, "reason": "unknown session"}
    assert req(srv, "GET", "/session/a/dismiss")[0] == 405


def test_state_lists_dismissed_sessions_and_show_brings_one_back(srv):
    req(srv, "POST", "/session", {"id": "a", "cwd": "/x/PA", "harness": "claude"})
    req(srv, "POST", "/session/a/dismiss")
    st = req(srv, "GET", "/state")[1]
    assert st["sessions"] == [] and [(s["id"], s["label"]) for s in st["dismissed"]] == [("a", "PA · Claude")]
    assert req(srv, "POST", "/session/a/show") == (200, {"ok": True, "session": "a"})
    st = req(srv, "GET", "/state")[1]
    assert [s["id"] for s in st["sessions"]] == ["a"] and st["dismissed"] == []
    assert req(srv, "POST", "/session/a/show")[1] == {"ok": False, "reason": "not dismissed"}
    assert req(srv, "GET", "/session/a/show")[0] == 405


# ---------- S10: the session voice (for everyone since D24) ----------

def test_any_voice_is_set_per_session_over_http_with_no_key(srv):
    """D24: a voice per session is for everyone, with no key."""
    from tokenvoice import voices

    req(srv, "POST", "/session", {"id": "a"})
    for v in sorted(voices.IDS):
        assert req(srv, "POST", "/session/a/voice", {"voice_id": v})[1] == {"ok": True, "session": "a", "voice_id": v}
        assert req(srv, "GET", "/state")[1]["sessions"][0]["voice_id"] == v
    assert req(srv, "POST", "/session/a/voice", {"voice_id": None})[1]["voice_id"] is None


@pytest.mark.parametrize("body", [{}, {"voice_id": 3}, {"voice_id": ["anna"]}, {"voice_id": "nobody"}])
def test_a_session_voice_must_be_a_catalog_voice_or_null(srv, body):
    req(srv, "POST", "/session", {"id": "a"})
    assert req(srv, "POST", "/session/a/voice", body)[0] == 400


def test_state_carries_the_acknowledgements_for_the_screen(srv):
    """Fitness #9, screen side: the Acknowledgements screen shows exactly what the catalog credits."""
    from tokenvoice import voices

    acks = req(srv, "GET", "/state")[1]["catalog"]["acknowledgements"]
    assert acks == voices.acknowledgements()
    for v in voices.VOICES:
        assert v.name in acks


# ---------- S31: every session speaks; no voice session, no plan in /state (D24) ----------

def test_there_is_no_voice_session_route(srv):
    req(srv, "POST", "/session", {"id": "a"})
    assert req(srv, "POST", "/voice-session", {"id": "a"})[0] == 404


def test_state_has_no_plan_voice_session_or_locked_field(srv):
    for sid in ("a", "b"):
        req(srv, "POST", "/session", {"id": sid})
    req(srv, "POST", "/session/a/focus", {"focused": True})
    st = req(srv, "GET", "/state")[1]
    assert "plan" not in st and "voice_session" not in st and "account" not in st
    assert [s for s in st["sessions"] if "locked" in s] == []


@pytest.mark.parametrize("method", ["GET", "POST", "DELETE"])
def test_there_is_no_entitlement_route(srv, method):
    """S32 (D24): no license code is left, so tokenvoiced takes no entitlement."""
    assert req(srv, method, "/entitlement", {"signed": "x"})[0] == 404


def test_a_reply_in_a_session_that_is_not_current_is_held_not_refused(srv):
    for sid in ("a", "b"):
        req(srv, "POST", "/session", {"id": sid})
    req(srv, "POST", "/session/a/focus", {"focused": True})
    res = req(srv, "POST", "/session/b/reply", {"text": "A reply from the other session, long enough to speak."})[1]
    assert res["held"] is True and "reason" not in res


# ---------- S27: POST /unwrapped tells the panel why a session stays silent ----------

def unwrapped(httpd):
    return req(httpd, "GET", "/state")[1]["unwrapped"]


def hint(httpd, harness="claude", where="terminal"):
    return req(httpd, "POST", "/unwrapped", {"harness": harness, "where": where})


def test_state_has_no_unwrapped_session_at_first(world):
    assert unwrapped(world["httpd"]) is None


def test_an_unwrapped_terminal_session_without_aliases_says_no_aliases(world):
    httpd = world["httpd"]
    assert hint(httpd) == (200, {"ok": True})
    u = unwrapped(httpd)
    assert {k: u[k] for k in ("harness", "where", "cause", "rc")} == \
        {"harness": "claude", "where": "terminal", "cause": "no-aliases", "rc": "~/.zshrc"}
    assert isinstance(u["at"], (int, float))


def test_with_the_aliases_in_place_the_cause_is_an_old_window(world):
    httpd = world["httpd"]
    req(httpd, "POST", "/integrations/install", {"items": ["aliases"]})
    hint(httpd, "codex")
    assert unwrapped(httpd)["cause"] == "old-window"


def test_an_outdated_alias_block_says_aliases_outdated(world):
    httpd, home = world["httpd"], world["home"]
    req(httpd, "POST", "/integrations/install", {"items": ["aliases"]})
    rc = home / ".zshrc"
    rc.write_text(rc.read_text().replace("alias codex=", "alias codexx="))
    hint(httpd)
    assert unwrapped(httpd)["cause"] == "aliases-outdated"


def test_an_editor_extension_says_ide_whatever_the_aliases(world):
    httpd = world["httpd"]
    req(httpd, "POST", "/integrations/install", {"items": ["aliases"]})
    hint(httpd, "claude", "ide")
    assert unwrapped(httpd)["cause"] == "ide"


def test_a_wrapped_session_of_that_harness_clears_the_hint(world):
    httpd = world["httpd"]
    hint(httpd, "claude")
    req(httpd, "POST", "/session", {"id": "a", "harness": "codex"})
    assert unwrapped(httpd) is not None  # another harness: still unexplained
    req(httpd, "POST", "/session", {"id": "b", "harness": "claude"})
    assert unwrapped(httpd) is None


def test_the_cause_follows_the_aliases_as_they_are_now(world):
    # Worked out on each /state read: an install or uninstall from the command line, which
    # tokenvoiced doesn't see, changes the hint as well as one through the app.
    httpd, ig = world["httpd"], world["ig"]
    hint(httpd)
    assert unwrapped(httpd)["cause"] == "no-aliases"
    ig.install(["aliases"])  # `tokenvoice install`
    assert unwrapped(httpd)["cause"] == "old-window"
    rc = world["home"] / ".zshrc"
    rc.write_text(rc.read_text().replace("alias claude=", "alias claudex="))  # edited by hand
    assert unwrapped(httpd)["cause"] == "aliases-outdated"
    ig.uninstall(["aliases"])
    assert unwrapped(httpd)["cause"] == "no-aliases"


@pytest.mark.parametrize("path", ["/integrations/install", "/integrations/uninstall"])
def test_an_install_through_the_app_keeps_the_hint(world, path):
    # The window the session ran in hasn't changed: only the cause it shows may.
    httpd = world["httpd"]
    hint(httpd)
    req(httpd, "POST", path, {"items": ["aliases"]})
    assert unwrapped(httpd)["harness"] == "claude"


@pytest.mark.parametrize("body", [{}, {"harness": "pi", "where": "terminal"}, {"harness": "claude", "where": "desktop"},
                                  {"harness": "claude"}, {"harness": 3, "where": "ide"}])
def test_unwrapped_needs_a_known_harness_and_place(world, body):
    assert req(world["httpd"], "POST", "/unwrapped", body)[0] == 400
    assert unwrapped(world["httpd"]) is None


def test_unwrapped_is_post_only_and_absent_without_integrations(world, srv):
    assert req(world["httpd"], "GET", "/unwrapped")[0] == 405
    assert hint(srv)[0] == 404
    assert req(srv, "GET", "/state")[1]["unwrapped"] is None


def test_an_old_window_names_the_file_the_aliases_are_in(world):
    httpd = world["httpd"]
    req(httpd, "POST", "/integrations/install", {"items": ["aliases"]})  # into ~/.zshrc
    world["ig"].shell = "/bin/bash"  # the login shell changed since
    hint(httpd)
    assert {k: unwrapped(httpd)[k] for k in ("cause", "rc")} == {"cause": "old-window", "rc": "~/.zshrc"}
