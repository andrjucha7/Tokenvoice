"""Voice on/off and per-session mute (docs/scope.md, "Voice on/off").

A session speaks only when voice is on AND that session is not muted. Silencing stops
speech at once and forgets what was queued; un-silencing stays quiet until the next new
reply. While silent nothing plays at all, not even on request (commands, overview clicks).
Replies are still stored. Voice on/off survives a restart; a mute lasts as long as the
session.
"""

from tokenvoice.conductor import Command, Conductor, Focus, Mute, Open, Reply, SessionEnded, Voice
from tokenvoice.player import ManualOut, Player
from tokenvoice.store import Store
from tokenvoice.settings import SettingsFile
from tokenvoice.synth import ToneSynth

from test_conductor import LATER, LONG, World, w  # noqa: F401  (w is the fixture)


def playing(w):
    return w.snap().playing


def session(w, sid):
    return next(s for s in w.c.state()["sessions"] if s["id"] == sid)


# ---------- global voice ----------

def test_voice_is_on_by_default(w):
    assert w.c.state()["voice"] is True


def test_turning_voice_off_stops_speech_at_once(w):
    w.start("a")
    w.send(Focus("a", True))
    w.reply("a")
    assert playing(w)
    assert w.send(Voice(False)) == {"voice": False}
    assert not playing(w) and not w.player.loaded()
    assert w.c.state()["voice"] is False


def test_reply_while_off_is_stored_but_not_spoken(w):
    w.start("a")
    w.send(Focus("a", True))
    w.send(Voice(False))
    r = w.reply("a")
    assert r["spoken"] is False and not playing(w)
    assert [x["id"] for x in session(w, "a")["replies"]] == [r["reply_id"]]


def test_turning_on_stays_quiet_until_the_next_reply(w):
    w.start("a", "b")
    w.send(Focus("a", True))
    w.send(Voice(False))
    w.reply("a")  # heard by nobody
    w.reply("b")  # would normally be held for b
    w.send(Voice(True))
    assert not playing(w)
    w.send(Focus("a", False))
    w.send(Focus("b", True))
    assert not playing(w)  # b's reply from while off is not held
    w.reply("b", LATER)
    assert playing(w)


def test_off_forgets_held_and_paused_replies(w):
    w.start("a", "b")
    w.send(Focus("a", True))
    w.reply("a")
    w.play(1)
    w.reply("b")  # held for b
    w.send(Voice(False))
    w.send(Voice(True))
    w.send(Focus("a", False))
    w.send(Focus("b", True))
    assert not playing(w)
    w.send(Focus("b", False))
    w.send(Focus("a", True))
    assert not playing(w)  # a's speech is not resumed either


def test_nothing_plays_on_request_while_off(w):
    w.start("a")
    w.send(Focus("a", True))
    r = w.reply("a")
    w.send(Voice(False))
    for action in ("toggle", "play", "replay", "back", "forward"):
        res = w.send(Command(action))
        assert res["ok"] is False and res["reason"] == "voice is off"
        assert not playing(w)


def test_overview_click_while_off_jumps_but_stays_silent(w):
    w.start("a", "b")
    w.send(Focus("b", True))
    r = w.reply("a")
    w.send(Voice(False))
    res = w.send(Open(r["reply_id"]))
    assert res["ok"] and res["jump"] == "exact" and res.get("silent") is True
    assert w.c.state()["armed"] is None
    w.send(Focus("b", False))
    w.send(Focus("a", True))
    assert not playing(w)


def test_voice_toggle(w):
    assert w.send(Voice(None)) == {"voice": False}
    assert w.send(Voice(None)) == {"voice": True}


def test_voice_setting_survives_a_restart(tmp_path):
    def conductor():
        return Conductor(Player(ToneSynth(sample_rate=1000), ManualOut()), Store(tmp_path), SettingsFile(tmp_path))

    conductor().handle(Voice(False), 1.0)
    assert conductor().state()["voice"] is False


# ---------- per-session mute ----------

def test_mute_stops_that_session_only(w):
    w.start("a", "b")
    w.send(Focus("a", True))
    w.reply("a")
    assert w.send(Mute("a", True)) == {"ok": True, "session": "a", "muted": True}
    assert not playing(w) and session(w, "a")["muted"] is True
    w.send(Focus("a", False))
    w.send(Focus("b", True))
    w.reply("b")
    assert playing(w)


def test_muted_session_is_silent_even_on_request(w):
    w.start("a")
    w.send(Focus("a", True))
    w.send(Mute("a", True))
    r = w.reply("a")
    assert r["spoken"] is False and not playing(w)
    res = w.send(Command("replay"))
    assert res == {"ok": False, "reason": "session is muted"}
    assert w.send(Open(r["reply_id"])).get("silent") is True
    assert not playing(w)


def test_unmute_stays_quiet_until_the_next_reply(w):
    w.start("a", "b")
    w.send(Focus("b", True))
    w.send(Mute("a", True))
    w.reply("a")
    w.send(Mute("a", False))
    w.send(Focus("b", False))
    w.send(Focus("a", True))
    assert not playing(w)
    w.reply("a", LATER)
    assert playing(w)


def test_mute_without_session_means_the_focused_one(w):
    assert w.send(Mute(None, True)) == {"ok": False, "reason": "no focused session"}
    w.start("a")
    w.send(Focus("a", True))
    assert w.send(Mute(None, None))["muted"] is True  # toggle
    assert w.send(Mute(None, None))["muted"] is False


def test_mute_while_voice_off_is_kept_for_later(w):
    w.start("a")
    w.send(Focus("a", True))
    w.send(Voice(False))
    w.send(Mute("a", True))
    w.send(Voice(True))
    w.reply("a")
    assert not playing(w) and session(w, "a")["muted"] is True


def test_mute_survives_a_tokenvoiced_restart_but_not_the_session(tmp_path):
    def conductor():
        return Conductor(Player(ToneSynth(sample_rate=1000), ManualOut()), Store(tmp_path), SettingsFile(tmp_path))

    meta = {"cwd": "/x/a", "harness": "claude"}
    c = conductor()
    c.handle(Focus("a", True, meta), 1.0)
    c.handle(Mute("a", True), 1.0)

    c = conductor()  # tokenvoiced restarted; the wrapper re-registers on its next focus
    c.handle(Focus("a", True, meta), 2.0)
    assert c.handle(Reply("a", LONG), 2.0)["spoken"] is False

    c.handle(SessionEnded("a"), 3.0)
    c = conductor()
    c.handle(Focus("a", True, meta), 4.0)  # same id again: a fresh session speaks
    assert c.handle(Reply("a", LATER), 4.0)["spoken"] is True
