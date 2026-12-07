"""Event-sequence tests for every playback rule in docs/scope.md."""

import json
import time

import pytest

from tokenvoice.conductor import (
    ARM_TTL_S,
    REVOKE_IGNORE_S,
    REVOKE_UNDO_S,
    AppFocus,
    Command,
    Conductor,
    ConfigChanged,
    Dismiss,
    Focus,
    LanguageRemoved,
    Mute,
    Open,
    Prompt,
    Reply,
    Revoke,
    SessionEnded,
    SessionStarted,
    Show,
    Tick,
    Undo,
    label,
)
from tokenvoice.config import Config
from tokenvoice.player import ManualOut, Player
from tokenvoice.store import Store
from tokenvoice.settings import SettingsFile
from tokenvoice import voices
from tokenvoice.synth import ToneSynth

SR = 1000
LONG = "This is a long sentence that keeps going for a while. " * 30  # ~20 s of tone
LATER = "A later reply that also keeps going for a while. " * 30  # not a duplicate of LONG (D9)


class FakeJumper:
    def __init__(self):
        self.calls = []

    def jump(self, meta):
        self.calls.append(meta)
        return "exact"


def restarted(tmp_path) -> Conductor:
    """A fresh conductor on the same store and settings: tokenvoiced after a restart."""
    return Conductor(Player(ToneSynth(sample_rate=SR), ManualOut()), Store(tmp_path), SettingsFile(tmp_path))


class World:
    def __init__(self, tmp_path):
        self.out = ManualOut()
        self.player = Player(ToneSynth(sample_rate=SR), self.out)
        self.store = Store(tmp_path)
        self.jumper = FakeJumper()
        self.installed = set(voices.MODELS)
        self.c = Conductor(self.player, self.store, SettingsFile(tmp_path), self.jumper,
                           installed=lambda lang: lang in self.installed)
        self.now = 1000.0

    def send(self, event):
        return self.c.handle(event, self.now)

    def start(self, *ids):
        for sid in ids:
            self.send(SessionStarted(sid, {"cwd": f"/x/{sid}", "harness": "claude", "terminal": "pane"}))

    def reply(self, sid, text=LONG):
        r = self.send(Reply(sid, text))
        self.settle()
        return r

    def settle(self):
        end = time.time() + 2
        while self.player.loaded() and not self.player.snapshot().done:
            assert time.time() < end
            time.sleep(0.005)

    def play(self, seconds):
        self.out.advance(seconds)

    def snap(self):
        return self.player.snapshot()


@pytest.fixture
def w(tmp_path):
    return World(tmp_path)


def test_focused_reply_plays(w):
    w.start("a")
    w.send(Focus("a", True))
    r = w.reply("a")
    assert r["spoken"] and w.snap().playing and w.snap().reply_id == r["reply_id"]


@pytest.mark.parametrize("text, lang", [(LONG, "en"), ("Das ist eine deutsche Antwort, und sie ist lang genug für die Erkennung der Sprache.", "de")])
def test_reply_is_spoken_in_the_default_voice_for_its_language(w, text, lang):
    w.start("a")
    w.send(Focus("a", True))
    w.reply("a", text)
    assert {c[1:] for c in w.player.synth.calls} == {(lang, voices.default_for(lang).id)}


ES = "He arreglado el error y las pruebas ya pasan. Estaba en el wrapper, como pensaba."
FR = "J'ai corrigé le bug et les tests passent maintenant. C'était dans le wrapper, comme prévu."


@pytest.mark.parametrize("text, lang", [(ES, "es"), (FR, "fr")])
def test_spanish_and_french_replies_are_spoken_in_their_language(w, text, lang):
    w.start("a")
    w.send(Focus("a", True))
    r = w.reply("a", text)
    assert {c[1:] for c in w.player.synth.calls} == {(lang, voices.default_for(lang).id)}
    assert w.store.get(r["reply_id"]).lang == lang


@pytest.mark.parametrize("first, lang", [(ES, "es"), (FR, "fr"), (LONG, "en")])
def test_an_unclear_reply_keeps_its_sessions_language(w, first, lang):
    w.start("a")
    w.reply("a", first)
    r = w.reply("a", "OK, merci!")
    assert w.store.get(r["reply_id"]).lang == lang
    w.player.synth.calls.clear()
    w.send(Focus("a", True))
    w.settle()
    assert {c[1] for c in w.player.synth.calls} == {lang}


def test_an_unclear_first_reply_is_english(w):
    w.start("a")
    assert w.store.get(w.reply("a", "OK.")["reply_id"]).lang == "en"


def test_unfocused_reply_is_held_and_plays_on_focus_in(w):
    w.start("a")
    r = w.reply("a")
    assert r["held"] and w.snap().reply_id is None
    w.send(Focus("a", True))
    w.settle()
    assert w.snap().reply_id == r["reply_id"] and w.snap().playing


def test_only_latest_held_reply_plays(w):
    w.start("a")
    w.reply("a", "First reply.")
    second = w.reply("a", "Second reply.")
    w.send(Focus("a", True))
    assert w.snap().reply_id == second["reply_id"]


def test_nothing_focused_is_silent(w):
    w.start("a", "b")
    w.reply("a")
    w.reply("b")
    assert not w.snap().playing
    assert not w.out.advance(0.5).any()


def test_focus_out_keeps_the_current_session_speaking(w):
    w.start("a")
    w.send(Focus("a", True))
    w.reply("a")
    w.play(3.0)
    w.send(Focus("a", False))  # off to the browser
    assert w.snap().playing and w.c.state()["focused"] == "a"
    w.play(1.0)
    w.send(Focus("a", True))  # back: nothing jumps
    assert w.snap().playing and w.snap().position_s == pytest.approx(4.0)


def test_reply_after_focus_out_plays_at_once(w):
    w.start("a")
    w.send(Focus("a", True))
    w.send(Focus("a", False))
    r = w.reply("a")
    assert r["spoken"] and w.snap().playing and w.snap().reply_id == r["reply_id"]


def test_commands_act_on_the_current_session_after_focus_out(w):
    w.start("a")
    w.send(Focus("a", True))
    w.reply("a")
    w.send(Focus("a", False))
    assert w.send(Command("toggle")) == {"ok": True}
    assert not w.snap().playing


def test_resume_after_manual_pause_rewinds_two_seconds(w):
    w.start("a")
    w.send(Focus("a", True))
    w.reply("a")
    w.play(3.0)
    w.send(Command("pause"))
    w.send(Command("play"))
    assert w.snap().playing and w.snap().position_s == pytest.approx(1.0)
    w.play(2.0)
    w.send(Command("toggle"))
    w.send(Command("toggle"))
    assert w.snap().playing and w.snap().position_s == pytest.approx(1.0)


def test_manual_pause_rewind_survives_a_session_switch(w):
    w.start("a", "b")
    w.send(Focus("a", True))
    w.reply("a")
    w.play(3.0)
    w.send(Command("pause"))
    w.send(Focus("b", True))
    w.send(Focus("a", True))
    assert not w.snap().playing and w.snap().position_s == pytest.approx(3.0)
    w.send(Command("toggle"))
    assert w.snap().playing and w.snap().position_s == pytest.approx(1.0)


def test_paused_reply_stays_paused_on_focus_in(w):
    w.start("a")
    w.send(Focus("a", True))
    w.reply("a")
    w.play(3.0)
    w.send(Command("pause"))
    w.send(Focus("a", False))
    w.send(Focus("a", True))
    assert not w.snap().playing and w.snap().position_s == pytest.approx(3.0)


def test_switching_sessions_keeps_each_position(w):
    w.start("a", "b")
    w.reply("b")  # held for b
    w.send(Focus("a", True))
    ra = w.reply("a")
    w.play(4.0)
    w.send(Focus("a", False))
    assert w.snap().playing  # in the browser, a keeps talking
    w.send(Focus("b", True))
    w.settle()
    assert w.snap().reply_id != ra["reply_id"] and w.snap().playing
    w.play(1.0)
    w.send(Focus("b", False))
    w.send(Focus("a", True))
    w.settle()
    s = w.snap()
    assert s.reply_id == ra["reply_id"] and s.playing and s.position_s == pytest.approx(4.0)


def test_focus_in_before_focus_out_of_other_session(w):
    w.start("a", "b")
    w.send(Focus("a", True))
    w.reply("a")
    w.play(1.0)
    w.send(Focus("b", True))  # b's focus-in arrives first
    w.send(Focus("a", False))
    assert not w.snap().playing
    assert w.c.state()["focused"] == "b"


def test_focusing_a_session_with_nothing_to_play_still_pauses_the_current_one(w):
    w.start("a", "b")
    w.send(Focus("a", True))
    w.reply("a")
    w.play(2.0)
    w.send(Focus("b", True))
    assert not w.snap().playing and w.c.state()["focused"] == "b"
    w.send(Focus("a", True))
    assert w.snap().playing and w.snap().position_s == pytest.approx(2.0)


def test_background_park_keeps_was_playing(w):
    w.start("a", "b", "c")
    w.send(Focus("a", True))
    ra = w.reply("a")
    w.play(3.0)
    w.send(Focus("a", False))
    w.reply("b")  # b isn't current: held
    w.send(Focus("b", True))  # loads b; a must still be remembered as playing
    w.send(Focus("b", False))
    w.send(Focus("a", True))
    w.settle()
    s = w.snap()
    assert s.reply_id == ra["reply_id"] and s.playing and s.position_s == pytest.approx(3.0)


def test_ending_the_current_session_clears_it(w):
    w.start("a")
    w.send(Focus("a", True))
    w.reply("a")
    w.send(Focus("a", False))
    w.send(SessionEnded("a"))
    assert w.c.state()["focused"] is None and not w.snap().playing


def test_pause_on_leave_restores_the_v1_behaviour(w):
    w.send(ConfigChanged(Config(pause_on_leave=True), []))
    w.start("a")
    w.send(Focus("a", True))
    w.reply("a")
    w.play(3.0)
    w.send(Focus("a", False))
    assert not w.snap().playing and w.snap().position_s == pytest.approx(3.0)
    held = w.reply("a", LATER)
    assert held["held"]
    w.send(Focus("a", True))
    w.settle()
    assert w.snap().reply_id == held["reply_id"] and w.snap().playing


def test_pause_on_leave_focus_in_rewinds_two_seconds(w):
    w.send(ConfigChanged(Config(pause_on_leave=True), []))
    w.start("a")
    w.send(Focus("a", True))
    w.reply("a")
    w.play(3.0)
    w.send(Focus("a", False))
    w.play(1.0)
    w.send(Focus("a", True))
    assert w.snap().playing and w.snap().position_s == pytest.approx(1.0)


def test_turning_pause_on_leave_off_applies_at_the_next_focus_change(w):
    w.send(ConfigChanged(Config(pause_on_leave=True), []))
    w.start("a")
    w.send(Focus("a", True))
    w.reply("a")
    w.send(ConfigChanged(Config(), []))
    w.send(Focus("a", False))
    assert w.snap().playing


def test_state_reports_the_config(w):
    st = w.c.state()
    assert st["pause_on_leave"] is False and st["config_problems"] == []
    w.send(ConfigChanged(Config(pause_on_leave=True), ["playback.x is odd"]))
    st = w.c.state()
    assert st["pause_on_leave"] is True and st["config_problems"] == ["playback.x is odd"]


def test_prompt_stops_speech(w):
    w.start("a")
    w.send(Focus("a", True))
    w.reply("a")
    w.play(1.0)
    w.send(Prompt("a"))
    assert w.snap().reply_id is None and not w.out.advance(0.5).any()


def test_prompt_drops_held_reply(w):
    w.start("a")
    w.reply("a")
    w.send(Prompt("a"))
    w.send(Focus("a", True))
    assert w.snap().reply_id is None


def test_prompt_in_other_session_does_not_stop(w):
    w.start("a", "b")
    w.send(Focus("a", True))
    w.reply("a")
    w.send(Prompt("b"))
    assert w.snap().playing


def test_new_reply_plays_even_when_paused(w):
    w.start("a")
    w.send(Focus("a", True))
    w.reply("a", "Old reply.")
    w.send(Command("pause"))
    new = w.reply("a", "New reply.")
    assert w.snap().playing and w.snap().reply_id == new["reply_id"]


def test_toggle_back_forward(w):
    w.start("a")
    w.send(Focus("a", True))
    w.reply("a", LONG * 3)
    w.play(7.0)
    w.send(Command("back"))
    assert w.snap().position_s == pytest.approx(2.0)
    w.send(Command("forward"))
    assert w.snap().position_s == pytest.approx(7.0)
    w.send(Command("toggle"))
    assert not w.snap().playing
    w.send(Command("toggle"))
    assert w.snap().playing


def test_replay_starts_over(w):
    w.start("a")
    w.send(Focus("a", True))
    w.reply("a")
    w.play(3.0)
    w.send(Command("replay"))
    assert w.snap().position_s == 0 and w.snap().playing


def test_replay_after_finish(w):
    w.start("a")
    w.send(Focus("a", True))
    r = w.reply("a", "Short.")
    w.play(5.0)
    assert not w.snap().playing
    w.send(Command("replay"))
    assert w.snap().playing and w.snap().reply_id == r["reply_id"]


def test_commands_need_a_focused_session(w):
    w.start("a")
    w.reply("a")
    assert w.send(Command("toggle")) == {"ok": False, "reason": "no focused session"}
    assert w.snap().reply_id is None


def test_toggle_plays_held_reply_of_focused_session(w):
    w.start("a")
    w.send(Focus("a", True))
    w.send(Command("stop"))
    w.send(Focus("a", False))
    r = w.reply("a")
    w.send(Focus("a", True))
    w.send(Command("pause"))
    w.send(Command("toggle"))
    assert w.snap().playing and w.snap().reply_id == r["reply_id"]


def test_unknown_command_raises(w):
    w.start("a")
    w.send(Focus("a", True))
    with pytest.raises(ValueError):
        w.send(Command("explode"))


def test_open_jumps_and_arms(w):
    w.start("a", "b")
    old = w.reply("a", "Old one.")
    w.reply("a", "New one.")
    w.send(Focus("b", True))
    res = w.send(Open(old["reply_id"]))
    assert res["armed"] and res["jump"] == "exact" and w.jumper.calls[0]["cwd"] == "/x/a"
    w.send(Focus("b", False))
    w.send(Focus("a", True))
    w.settle()
    assert w.snap().reply_id == old["reply_id"] and w.snap().playing


def test_armed_reply_expires(w):
    w.start("a")
    old = w.reply("a", "Old one.")
    new = w.reply("a", "New one.")
    w.send(Open(old["reply_id"]))
    w.now += ARM_TTL_S + 1
    w.send(Tick())
    assert w.c.state()["armed"] is None
    w.send(Focus("a", True))
    assert w.snap().reply_id == new["reply_id"]  # falls back to the held reply


def test_open_on_focused_session_plays_now(w):
    w.start("a")
    w.send(Focus("a", True))
    first = w.reply("a", "First.")
    w.reply("a", "Second.")
    res = w.send(Open(first["reply_id"]))
    assert res["playing"] and w.snap().reply_id == first["reply_id"]


def test_open_dead_session_fails(w):
    w.start("a")
    r = w.reply("a")
    w.send(SessionEnded("a"))
    assert w.send(Open(r["reply_id"]))["ok"] is False
    assert w.jumper.calls == []


def test_session_end_stops_its_audio(w):
    w.start("a")
    w.send(Focus("a", True))
    w.reply("a")
    w.send(SessionEnded("a"))
    assert w.snap().reply_id is None and w.c.state()["focused"] is None


def test_focus_with_meta_reregisters_after_restart(w):
    w.send(Focus("z", True, meta={"cwd": "/x/z"}))
    r = w.reply("z")
    assert r["spoken"]


def test_reply_with_only_code_is_stored_not_spoken(w):
    w.start("a")
    w.send(Focus("a", True))
    r = w.reply("a", "```py\nprint(1)\n```")
    assert r["spoken"] is False and w.store.get(r["reply_id"])


def test_state_groups_sessions(w):
    w.start("a", "b")
    w.reply("a", "# Fix the build\nDone.")
    w.send(Focus("b", True))
    st = w.c.state()
    assert st["focused"] == "b"
    a = next(s for s in st["sessions"] if s["id"] == "a")
    assert a["replies"][0]["title"] == "Fix the build" and a["pending"]
    assert a["label"] == "a · Claude · Pane"
    assert any(s["id"] == "b" and s["replies"] == [] for s in st["sessions"])


def test_label():
    assert label({"cwd": "/u/PA/", "branch": "main", "harness": "claude", "terminal": "pane"}) == "PA · main · Claude · Pane"
    assert label({"harness": "pi"}) == "Pi"


# ---------- desktop apps: Claude desktop's Code tab and Codex Desktop (S6, D15) ----------

CLAUDE_APP = "com.anthropic.claudefordesktop"
CODEX_APP = "com.openai.codex"
BROWSER = "com.apple.Safari"


def desktop(app, sid):
    harness = "claude" if app == CLAUDE_APP else "codex"
    return {"app": app, "harness": harness, "cwd": f"/x/{sid}", "branch": "main", "live": True}


def desktop_reply(w, app, sid, text=LONG):
    r = w.send(Reply(sid, text, desktop(app, sid)))
    w.settle()
    return r


def test_a_prompt_with_meta_registers_an_unknown_session(w):
    w.send(Prompt("d1", desktop(CLAUDE_APP, "d1")))
    [s] = w.c.state()["sessions"]
    assert s["id"] == "d1" and s["live"] and s["label"] == "d1 · main · Claude · Claude desktop"


def test_a_prompt_without_meta_from_an_unknown_session_is_still_ignored(w):
    w.send(Prompt("ghost"))
    assert w.c.state()["sessions"] == []


def test_app_focus_makes_the_apps_latest_session_current(w):
    w.send(AppFocus(BROWSER))  # neither desktop app is in front: their replies are held
    desktop_reply(w, CLAUDE_APP, "old", "An older reply.")
    w.now += 10
    newest = desktop_reply(w, CLAUDE_APP, "new")
    assert newest["held"]
    w.send(AppFocus(CLAUDE_APP))
    w.settle()
    assert w.c.state()["focused"] == "new" and w.snap().reply_id == newest["reply_id"] and w.snap().playing


def test_switching_apps_parks_and_resumes_without_a_rewind(w):
    w.start("t")
    w.send(Focus("t", True))
    w.reply("t")
    w.play(3.0)
    w.send(Focus("t", False))  # off to Codex Desktop
    w.send(AppFocus(BROWSER))
    held = desktop_reply(w, CODEX_APP, "cx")
    w.send(AppFocus(CODEX_APP))
    w.settle()
    assert w.c.state()["focused"] == "cx" and w.snap().reply_id == held["reply_id"]
    w.play(2.0)
    w.send(AppFocus(BROWSER))
    w.send(Focus("t", True))  # back to the terminal: it resumes where it stopped
    assert w.c.state()["focused"] == "t" and w.snap().playing and w.snap().position_s == pytest.approx(3.0)
    w.send(Focus("t", False))
    w.send(AppFocus(CODEX_APP))  # and back to Codex Desktop, no rewind
    assert w.c.state()["focused"] == "cx" and w.snap().playing and w.snap().position_s == pytest.approx(2.0)


def test_app_focus_of_another_app_changes_nothing(w):
    w.send(AppFocus(CLAUDE_APP))
    desktop_reply(w, CLAUDE_APP, "d1")
    w.play(3.0)
    w.send(AppFocus(BROWSER))
    assert w.c.state()["focused"] == "d1" and w.snap().playing
    w.play(1.0)
    w.send(AppFocus(CLAUDE_APP))
    assert w.snap().playing and w.snap().position_s == pytest.approx(4.0)


def test_with_pause_on_leave_another_app_pauses_and_coming_back_rewinds(w):
    w.send(ConfigChanged(Config(pause_on_leave=True), []))
    w.send(AppFocus(CLAUDE_APP))
    desktop_reply(w, CLAUDE_APP, "d1")
    w.play(3.0)
    w.send(AppFocus(BROWSER))
    assert not w.snap().playing and w.c.state()["focused"] is None
    w.play(1.0)
    w.send(AppFocus(CLAUDE_APP))
    assert w.snap().playing and w.snap().position_s == pytest.approx(1.0)


def test_with_pause_on_leave_another_app_leaves_a_wrapped_session_to_its_wrapper(w):
    # The terminal's own activation arrives around the wrapper's focus-in; it mustn't pause it.
    w.send(ConfigChanged(Config(pause_on_leave=True), []))
    w.start("t")
    w.send(Focus("t", True))
    w.reply("t")
    w.send(AppFocus("com.apple.Terminal"))
    assert w.snap().playing and w.c.state()["focused"] == "t"


def test_a_session_that_registers_while_its_app_is_in_front_becomes_current(w):
    w.start("t")
    w.send(Focus("t", True))
    w.reply("t")
    w.send(Focus("t", False))
    w.send(AppFocus(CLAUDE_APP))
    w.send(Prompt("d1", desktop(CLAUDE_APP, "d1")))
    assert w.c.state()["focused"] == "d1" and not w.snap().playing  # the terminal's reply is parked
    r = desktop_reply(w, CLAUDE_APP, "d1")
    assert r["spoken"] and w.snap().reply_id == r["reply_id"] and w.snap().playing


def test_a_first_reply_registers_and_plays_at_once_when_its_app_is_in_front(w):
    w.send(AppFocus(CODEX_APP))
    r = desktop_reply(w, CODEX_APP, "cx")
    assert r["spoken"] and w.snap().playing


def test_a_session_of_an_app_in_the_back_does_not_take_over(w):
    w.send(AppFocus(CLAUDE_APP))
    w.send(Prompt("cx", desktop(CODEX_APP, "cx")))
    r = desktop_reply(w, CODEX_APP, "cx")
    assert r["held"] and w.c.state()["focused"] is None


def test_a_prompt_in_another_tab_of_the_app_in_front_makes_that_tab_current(w):
    # Tabs inside one app are invisible to FrontmostWatcher; typing a prompt says where you are.
    w.send(AppFocus(BROWSER))
    desktop_reply(w, CLAUDE_APP, "tab2", "Done.")
    w.now += 1
    desktop_reply(w, CLAUDE_APP, "tab1")
    w.send(AppFocus(CLAUDE_APP))
    assert w.c.state()["focused"] == "tab1"
    desktop_reply(w, CLAUDE_APP, "tab2", "Done again.")  # finished in the background: no take-over
    assert w.c.state()["focused"] == "tab1"
    w.send(Prompt("tab2", desktop(CLAUDE_APP, "tab2")))
    assert w.c.state()["focused"] == "tab2"


def test_a_prompt_in_a_tab_with_a_held_reply_does_not_start_that_reply(w):
    # The new prompt supersedes the held reply: it must not load, play and stop it (a blip).
    w.send(AppFocus(BROWSER))
    desktop_reply(w, CLAUDE_APP, "tab2", "Done.")
    w.now += 1
    desktop_reply(w, CLAUDE_APP, "tab1")
    w.send(AppFocus(CLAUDE_APP))
    desktop_reply(w, CLAUDE_APP, "tab2", "Held while tab1 talks.")
    loads = []
    real_load = w.player.load
    w.player.load = lambda *a, **k: loads.append(a) or real_load(*a, **k)
    w.send(Prompt("tab2", desktop(CLAUDE_APP, "tab2")))
    assert w.c.state()["focused"] == "tab2"
    assert loads == []


def test_a_wrapped_session_from_a_desktop_apps_terminal_is_not_a_desktop_session(w):
    # A wrapper inside some app carries that app as bundle_id, never as `app`.
    w.send(SessionStarted("t", {"cwd": "/x/t", "harness": "claude", "bundle_id": CLAUDE_APP}))
    w.reply("t")
    w.send(AppFocus(CLAUDE_APP))
    assert w.c.state()["focused"] is None


def test_label_names_the_desktop_app():
    assert label(desktop(CLAUDE_APP, "app")) == "app · main · Claude · Claude desktop"
    assert label(desktop(CODEX_APP, "app")) == "app · main · Codex · Codex Desktop"


def test_an_overview_click_on_a_desktop_reply_jumps_to_its_app(w):
    r = desktop_reply(w, CODEX_APP, "d1")
    w.send(Open(r["reply_id"]))
    assert w.jumper.calls[-1]["app"] == CODEX_APP


# ---------- S8b: the onboarding's test sentence ----------

def test_the_test_sentence_plays_in_the_default_voice_outside_every_session(w):
    from tokenvoice.conductor import TEST_REPLY_ID, TEST_SENTENCES, SpeakTest

    r = w.send(SpeakTest())
    w.settle()
    st = w.c.state()
    assert r == {"ok": True, "reply_id": TEST_REPLY_ID}
    assert st["sessions"] == [] and st["now_playing"]["session_id"] is None
    assert st["now_playing"]["reply_id"] == TEST_REPLY_ID and w.snap().playing
    assert {c[1:] for c in w.player.synth.calls} == {("en", voices.default_for("en").id)}
    assert "TokenVoice" in TEST_SENTENCES["en"] and w.store.recent() == []


def test_the_test_sentence_parks_the_current_reply_and_play_brings_it_back(w):
    from tokenvoice.conductor import SpeakTest

    w.start("a")
    w.send(Focus("a", True))
    r = w.reply("a")
    w.play(3.0)
    w.send(SpeakTest())
    assert w.c.state()["now_playing"]["session_id"] is None
    w.send(Command("play"))
    assert w.snap().reply_id == r["reply_id"] and w.snap().playing
    assert w.snap().position_s == pytest.approx(3.0)


def test_the_test_sentence_plays_even_with_the_voice_off(w):
    # The user asked for it on purpose; voice off silences agents, not this button.
    from tokenvoice.conductor import SpeakTest, Voice

    w.send(Voice(False))
    w.send(SpeakTest())
    w.settle()
    assert w.snap().playing


def test_toggle_pauses_and_resumes_the_test_sentence_not_a_session(w):
    # The Listen page's play/pause button: the sentence plays outside every session,
    # so toggle acts on it even with a focused session holding a reply.
    from tokenvoice.conductor import TEST_REPLY_ID, SpeakTest

    w.start("a")
    w.send(Focus("a", True))
    w.reply("a")
    w.play(1.0)
    w.send(SpeakTest())
    w.settle()
    assert w.send(Command("toggle")) == {"ok": True}
    assert w.snap().reply_id == TEST_REPLY_ID and not w.snap().playing
    assert w.send(Command("toggle")) == {"ok": True}
    assert w.snap().reply_id == TEST_REPLY_ID and w.snap().playing


def test_toggle_pauses_the_test_sentence_with_no_session_at_all(w):
    from tokenvoice.conductor import SpeakTest

    w.send(SpeakTest())
    w.settle()
    assert w.send(Command("pause")) == {"ok": True}
    assert not w.snap().playing


def test_a_focus_in_ends_the_test_sentence_so_toggle_is_the_sessions_again(w):
    # Review S8b: a paused test sentence left behind by the onboarding must not keep
    # taking the toggle hotkey once you are back in a terminal.
    from tokenvoice.conductor import TEST_REPLY_ID, SpeakTest

    w.start("a")
    w.send(Focus("a", True))
    r = w.reply("a")
    w.play(1.0)
    w.send(SpeakTest())
    w.settle()
    w.send(Command("pause"))
    w.send(Focus("a", True))
    assert w.snap().reply_id != TEST_REPLY_ID or w.snap().finished
    w.send(Command("toggle"))
    assert w.snap().reply_id == r["reply_id"] and w.snap().playing


def test_the_test_timeline_is_there_only_while_the_test_sentence_is_loaded(w):
    from tokenvoice.conductor import TEST_REPLY_ID, SpeakTest

    assert w.c.test_timeline() is None
    w.send(SpeakTest())
    w.settle()
    t = w.c.test_timeline()
    assert t["reply_id"] == TEST_REPLY_ID and t["done"] and t["levels"] and t["sentences"]
    w.player.load("other", ["hello"], "en", voice_id="jane")
    assert w.c.test_timeline() is None


# ---------- S9: the configured default voices and storage limits ----------

@pytest.mark.parametrize("text, lang", [(LONG, "en"), ("Das ist eine deutsche Antwort, und sie ist lang genug für die Erkennung der Sprache.", "de")])
def test_a_reply_uses_the_configured_voice_for_its_language(w, text, lang):
    w.send(ConfigChanged(Config(voices={"en": "anna", "de": "michael"}), []))
    w.start("a")
    w.send(Focus("a", True))
    w.reply("a", text)
    assert {c[1:] for c in w.player.synth.calls} == {(lang, {"en": "anna", "de": "michael"}[lang])}


def test_a_language_without_a_configured_voice_keeps_the_default(w):
    w.send(ConfigChanged(Config(voices={"de": "michael"}), []))
    w.start("a")
    w.send(Focus("a", True))
    w.reply("a")
    assert {c[1:] for c in w.player.synth.calls} == {("en", voices.default_for("en").id)}


def test_storage_limits_reach_the_store(w):
    w.send(ConfigChanged(Config(max_mb=5, idle_days=2), []))
    assert (w.store.max_total, w.store.idle_s) == (5_000_000, 2 * 86400)


def test_state_reports_the_config_in_effect(w):
    w.send(ConfigChanged(Config(pause_on_leave=True, voices={"de": "anna"}, max_mb=50, idle_days=3), []))
    st = w.c.state()
    assert st["config"] == {"pause_on_leave": True, "voices": {"en": "jane", "de": "anna", "es": "jane", "fr": "jane"},
                            "max_mb": 50, "idle_days": 3}
    langs = st["catalog"]["languages"]
    assert [(x["code"], x["name"]) for x in langs] == [("en", "English"), ("de", "German"),
                                                       ("es", "Spanish"), ("fr", "French")]
    assert all(250_000_000 < x["size_bytes"] < 260_000_000 for x in langs)  # model + tokenizer + 5 voices
    assert [x["required"] for x in langs] == [True, False, False, False]  # English must stay installed
    assert st["catalog"]["storage"] == {
        "max_mb": {"min": 5, "max": 1000, "choices": [5, 10, 20, 50, 100, 200, 500, 1000]},
        "idle_days": {"min": 1, "max": 365, "choices": [1, 3, 7, 14, 30, 90, 365]}}
    assert {v["id"] for v in st["catalog"]["voices"]} == {"jane", "anna", "alba", "charles", "michael"}
    assert {"id": "jane", "name": "Sarah", "gender": "female"} in st["catalog"]["voices"]


@pytest.mark.parametrize("lang, voice", [("de", "michael"), ("en", "charles")])
def test_the_test_sentence_plays_in_a_chosen_language_and_voice(w, lang, voice):
    from tokenvoice.conductor import TEST_SENTENCES, SpeakTest

    w.send(SpeakTest(lang, voice))
    w.settle()
    assert {c[1:] for c in w.player.synth.calls} == {(lang, voice)}
    assert " ".join(x["text"] for x in w.c.test_timeline()["sentences"]) == TEST_SENTENCES[lang]


def test_the_test_sentence_uses_the_configured_voice(w):
    from tokenvoice.conductor import SpeakTest

    w.send(ConfigChanged(Config(voices={"en": "alba"}), []))
    w.send(SpeakTest())
    w.settle()
    assert {c[1:] for c in w.player.synth.calls} == {("en", "alba")}


def test_every_language_tokenvoiced_speaks_has_a_test_sentence():
    from tokenvoice.conductor import TEST_SENTENCES

    assert set(TEST_SENTENCES) == set(voices.MODELS)  # /speak/test accepts every catalog language


# ---------- S3: duplicate replies (D9) ----------

def test_a_reply_identical_to_the_sessions_latest_is_ignored(w):
    w.start("a")
    w.send(Focus("a", True))
    first = w.reply("a", "Done. The tests pass.")
    w.send(Command("stop"))
    again = w.reply("a", "Done. The tests pass.")
    assert again == {"ok": False, "reason": "duplicate reply"}
    assert w.snap().reply_id is None
    assert [r.id for g in w.store.recent() for r in g.replies] == [first["reply_id"]]


def test_a_different_reply_in_between_makes_it_count_again(w):
    w.start("a")
    w.send(Focus("a", True))
    w.reply("a", "Done.")
    w.reply("a", "Something else.")
    assert w.reply("a", "Done.")["spoken"]


def test_the_same_text_in_another_session_is_not_a_duplicate(w):
    w.start("a", "b")
    w.reply("a", "Done.")
    assert w.reply("b", "Done.")["held"]


def test_a_duplicate_is_still_ignored_after_a_restart(w, tmp_path):
    w.start("a")
    w.reply("a", "Done.")
    again = World(tmp_path)
    again.start("a")
    assert again.send(Reply("a", "Done."))["reason"] == "duplicate reply"


# ---------- S3: dismiss ----------

def shown(w):
    return [s["id"] for s in w.c.state()["sessions"]]


def test_a_dismissed_session_is_hidden_and_silent_until_its_next_reply(w):
    w.start("a", "b")
    w.send(Focus("a", True))
    w.reply("a")
    assert w.snap().playing
    assert w.send(Dismiss("a")) == {"ok": True, "session": "a"}
    assert "a" not in shown(w) and "b" in shown(w)
    assert not w.snap().playing
    w.send(Command("play"))
    assert not w.snap().playing  # what was loaded for it is forgotten
    r = w.reply("a", LATER)
    assert "a" in shown(w) and r["spoken"] and w.snap().playing


def test_a_dismissed_session_with_a_held_reply_forgets_it(w):
    w.start("a", "b")
    w.send(Focus("b", True))
    w.reply("a")
    w.send(Dismiss("a"))
    w.send(Focus("a", True))
    assert not w.snap().playing


def test_dismissing_an_unknown_session_changes_nothing(w):
    assert w.send(Dismiss("nope")) == {"ok": False, "reason": "unknown session"}


def test_an_ended_session_with_history_can_be_dismissed(w):
    w.start("a")
    w.reply("a")
    w.send(SessionEnded("a"))
    assert w.send(Dismiss("a"))["ok"] and "a" not in shown(w)


def test_dismiss_is_forgotten_by_a_restart(w, tmp_path):
    w.start("a")
    w.reply("a")
    w.send(Dismiss("a"))
    assert "a" in shown(World(tmp_path))


# ---------- S17: dismissed sessions in /state, and Show ----------

def dismissed(w):
    return [s["id"] for s in w.c.state()["dismissed"]]


def test_state_lists_a_dismissed_session_apart_with_its_replies(w):
    w.start("a", "b")
    first = w.reply("a")
    w.send(Dismiss("a"))
    assert shown(w) == ["b"] and dismissed(w) == ["a"]
    d = w.c.state()["dismissed"][0]
    assert d["label"] == "a · Claude · Pane" and d["replies"][0]["id"] == first["reply_id"]


def test_a_revoked_session_is_in_neither_list(w):
    w.start("a", "b")
    w.reply("a")
    w.send(Dismiss("a"))
    w.send(Revoke("a"))
    assert "a" not in shown(w) and dismissed(w) == []


def test_show_puts_a_dismissed_session_back_in_the_panel_silent(w):
    w.start("a", "b")
    w.send(Focus("b", True))
    w.reply("a")
    w.send(Dismiss("a"))
    assert w.send(Show("a")) == {"ok": True, "session": "a"}
    assert shown(w) == ["a", "b"] and dismissed(w) == []
    w.send(Focus("a", True))
    assert not w.snap().playing  # what was held for it stays forgotten
    assert w.reply("a", LATER)["spoken"]


def test_a_dismissed_session_is_not_listed_as_focused(w):
    w.start("a", "b")
    w.send(Focus("a", True))
    w.send(Dismiss("a"))
    assert w.c.state()["focused"] is None and w.c.state()["dismissed"][0]["focused"] is False


def test_opening_a_reply_of_a_dismissed_session_shows_it_and_plays(w):
    w.start("a", "b")
    w.send(Focus("a", True))
    r = w.reply("a")
    w.send(Dismiss("a"))
    res = w.send(Open(r["reply_id"]))
    assert res["playing"] and w.snap().reply_id == r["reply_id"]
    assert shown(w) == ["a", "b"] and dismissed(w) == []


def test_show_needs_a_dismissed_session(w):
    w.start("a")
    before = w.c.state()
    assert w.send(Show("a")) == {"ok": False, "reason": "not dismissed"}
    assert w.c.state() == before  # changes nothing
    assert w.send(Show("nope")) == {"ok": False, "reason": "unknown session"}
    w.send(Dismiss("a"))
    w.send(Revoke("a"))
    assert w.send(Show("a")) == {"ok": False, "reason": "session was revoked"}


# ---------- S3: revoke and undo ----------

def stored(w):
    return [g.session["id"] for g in w.store.recent()]


def test_a_revoked_session_is_hidden_and_stopped_at_once(w):
    w.start("a", "b")
    w.send(Focus("a", True))
    w.reply("a")
    assert w.send(Revoke("a")) == {"ok": True, "session": "a", "until": w.now + REVOKE_UNDO_S}
    assert shown(w) == ["b"] and not w.snap().playing
    assert w.c.state()["revoking"] == [{"id": "a", "label": "a · Claude · Pane", "until": w.now + REVOKE_UNDO_S}]
    assert w.send(Command("play"))["ok"] is False


def test_undo_within_the_window_brings_it_back_as_it_was(w):
    w.start("a")
    first = w.reply("a")
    w.send(Mute("a", True))
    w.send(Revoke("a"))
    w.now += REVOKE_UNDO_S - 1
    w.send(Tick())
    assert w.send(Undo("a")) == {"ok": True, "session": "a"}
    s = w.c.state()
    assert s["revoking"] == [] and shown(w) == ["a"]
    assert s["sessions"][0]["muted"] and s["sessions"][0]["replies"][0]["id"] == first["reply_id"]
    w.now += REVOKE_IGNORE_S
    w.send(Tick())
    assert stored(w) == ["a"]  # the undo cancelled the delete


def test_after_the_window_the_next_tick_deletes_its_history(w, tmp_path):
    w.start("a", "b")
    w.reply("a")
    w.reply("b", LATER)
    w.send(Revoke("a"))
    w.now += REVOKE_UNDO_S
    w.send(Tick())
    assert stored(w) == ["b"] and w.c.state()["revoking"] == []
    assert len(list((tmp_path / "sessions").glob("*.json"))) == 1
    assert w.send(Undo("a")) == {"ok": False, "reason": "nothing to undo"}


def test_an_undo_after_the_window_fails_even_before_the_next_tick(w):
    w.start("a")
    w.reply("a")
    w.send(Revoke("a"))
    w.now += REVOKE_UNDO_S + 0.5
    assert w.send(Undo("a")) == {"ok": False, "reason": "nothing to undo"}
    assert shown(w) == []
    w.send(Tick())
    assert stored(w) == []


def test_a_revoked_session_with_a_held_reply_forgets_it(w):
    w.start("a", "b")
    w.send(Focus("b", True))
    w.reply("a")
    w.send(Revoke("a"))
    w.send(Undo("a"))
    w.send(Focus("a", True))
    assert not w.snap().playing


def test_a_mute_without_an_id_leaves_a_hidden_focused_session_alone(w):
    w.start("a")
    w.send(Focus("a", True))
    w.reply("a")
    for hide in (Revoke("a"), Dismiss("a")):
        w.send(hide)
        assert w.c.state()["focused"] is None
        assert w.send(Mute(None, None)) == {"ok": False, "reason": "no focused session"}
        w.send(Undo("a")) if isinstance(hide, Revoke) else w.reply("a", LATER)
        assert not w.c.state()["sessions"][0]["muted"]


def test_revoking_or_undoing_an_unknown_session_changes_nothing(w):
    assert w.send(Revoke("nope")) == {"ok": False, "reason": "unknown session"}
    assert w.send(Undo("nope")) == {"ok": False, "reason": "nothing to undo"}


def test_a_restart_inside_the_window_deletes_on_start(w, tmp_path):
    w.start("a")
    w.reply("a")
    w.send(Mute("a", True))
    w.send(Revoke("a"))
    again = World(tmp_path)
    assert stored(again) == [] and again.c.state()["revoking"] == []
    assert json.loads((tmp_path / "settings.json").read_text())["muted"] == []


def test_a_revoked_id_is_ignored_for_seven_days_even_after_a_restart(w, tmp_path):
    meta = {"cwd": "/x/a", "harness": "claude", "terminal": "pane"}
    w.start("a")
    w.reply("a")
    w.send(Revoke("a"))
    w.now += REVOKE_UNDO_S
    w.send(Tick())
    for world in (w, World(tmp_path)):
        world.now = w.now
        for event in (SessionStarted("a", meta), Focus("a", True, meta), Prompt("a", meta), Reply("a", LATER, meta)):
            assert world.send(event) == {"ok": False, "reason": "session was revoked"}
        assert shown(world) == [] and stored(world) == [] and not world.snap().playing


def test_after_seven_days_the_id_is_forgotten_and_starts_fresh(w, tmp_path):
    w.start("a")
    w.reply("a")
    w.send(Revoke("a"))
    w.now += REVOKE_IGNORE_S + 1
    w.send(Tick())
    assert "a" not in json.loads((tmp_path / "settings.json").read_text())["revoked"]
    w.start("a")
    w.send(Focus("a", True))
    assert w.reply("a")["spoken"] and shown(w) == ["a"]


# ---------- S24: a reply in a language that isn't downloaded ----------

ES_LONG = (ES + " ") * 20
FR_LONG = (FR + " ") * 20


def test_a_reply_in_a_missing_language_is_saved_but_not_spoken(w):
    w.installed = {"en", "de"}
    w.start("a")
    w.send(Focus("a", True))
    r = w.reply("a", ES)
    assert r["spoken"] is False and r["reason"] == "language not downloaded: es"
    assert w.store.get(r["reply_id"]).lang == "es"
    assert w.player.loaded() is None and w.player.synth.calls == []


def test_a_held_reply_in_a_missing_language_doesnt_play_on_focus(w):
    w.installed = {"en"}
    w.start("a", "b")
    w.send(Focus("b", True))
    w.reply("a", ES)
    w.send(Focus("a", True))
    assert w.player.loaded() is None and w.player.synth.calls == []


def test_play_and_replay_refuse_a_reply_in_a_missing_language(w):
    w.installed = {"en"}
    w.start("a")
    w.send(Focus("a", True))
    w.reply("a", ES)
    for action in ("play", "toggle", "replay"):
        assert w.send(Command(action)) == {"ok": False, "reason": "language not downloaded: es"}
    assert w.player.loaded() is None and w.player.synth.calls == []


def test_once_downloaded_the_reply_waits_for_play_then_speaks_its_language(w):
    w.installed = {"en"}
    w.start("a")
    w.send(Focus("a", True))
    r = w.reply("a", ES)
    w.installed.add("es")
    assert w.player.loaded() is None  # it doesn't start by itself
    assert w.send(Command("play")) == {"ok": True}
    w.settle()
    assert w.snap().playing and w.snap().reply_id == r["reply_id"]
    assert {c[1] for c in w.player.synth.calls} == {"es"}


def test_removing_a_language_stops_its_playing_reply(w):
    w.start("a")
    w.send(Focus("a", True))
    r = w.reply("a", FR_LONG)
    w.play(1.0)
    assert w.snap().playing and w.snap().reply_id == r["reply_id"]
    w.installed.discard("fr")
    w.send(LanguageRemoved("fr"))
    assert not w.snap().playing and w.player.loaded() is None
    assert w.send(Command("play")) == {"ok": False, "reason": "language not downloaded: fr"}


def test_removing_another_language_leaves_the_playing_reply_alone(w):
    w.start("a")
    w.send(Focus("a", True))
    r = w.reply("a")
    w.play(1.0)
    w.installed.discard("fr")
    w.send(LanguageRemoved("fr"))
    assert w.snap().playing and w.snap().reply_id == r["reply_id"]


def test_opening_a_reply_in_a_missing_language_says_why_and_plays_nothing(w):
    w.installed = {"en"}
    w.start("a")
    w.send(Focus("a", True))
    r = w.reply("a", ES)
    res = w.send(Open(r["reply_id"]))
    assert res["ok"] and res["reason"] == "language not downloaded: es"
    assert w.player.loaded() is None and w.player.synth.calls == []


def test_a_newer_reply_in_a_missing_language_replaces_the_held_one(w):
    w.installed = {"en"}
    w.start("a", "b")
    w.send(Focus("b", True))
    assert w.reply("a")["held"]  # English, held for when "a" comes back
    w.reply("a", ES)  # newer, and not downloaded
    w.send(Focus("a", True))
    assert w.player.loaded() is None and w.player.synth.calls == []  # the older reply is stale


def test_after_a_finished_reply_play_brings_the_newer_missing_language_reply_once_downloaded(w):
    w.installed = {"en"}
    w.start("a")
    w.send(Focus("a", True))
    w.reply("a", "Done.")
    w.play(30.0)  # it finishes; the session still owns the player
    r = w.reply("a", ES)
    assert w.player.loaded() is None  # the old reply is gone: the card shows the note
    w.installed.add("es")
    assert w.send(Command("play")) == {"ok": True}
    w.settle()
    assert w.snap().reply_id == r["reply_id"]


# ---------- S31: every session speaks, every voice for everyone (D24) ----------

from tokenvoice.conductor import SetVoice  # noqa: E402

DE = "Das ist eine deutsche Antwort, und sie ist lang genug für die Erkennung der Sprache."


def spoken_voices(w):
    return {c[2] for c in w.player.synth.calls}


def test_replies_from_any_number_of_sessions_speak(w):
    """No session is silenced for not being "the voice session": a reply in a session that isn't
    current is held, not dropped, and plays when that session gets focus (D24)."""
    ids = ["a", "b", "c", "d", "e"]
    w.start(*ids)
    w.send(Focus("a", True))
    assert w.reply("a")["spoken"] is True
    held = {}
    for sid in ids[1:]:
        r = w.reply(sid, f"The reply of session {sid}, long enough to keep going for a while. " * 10)
        assert r == {"reply_id": r["reply_id"], "spoken": False, "held": True}
        held[sid] = r["reply_id"]
    for sid in ids[1:]:
        w.send(Focus(sid, True))
        w.settle()
        assert w.snap().reply_id == held[sid] and w.snap().playing, sid


def test_a_reply_in_any_session_can_be_opened_played_and_replayed(w):
    w.start("a", "b")
    w.send(Focus("a", True))
    r = w.reply("b", LATER)
    assert w.send(Open(r["reply_id"]))["ok"] is True
    w.send(Focus("b", True))
    w.settle()
    assert w.snap().reply_id == r["reply_id"] and w.snap().playing
    assert w.send(Command("replay")) == {"ok": True}
    assert w.send(Command("pause")) == {"ok": True}


def test_state_has_no_plan_voice_session_or_locked_field(w):
    w.start("a", "b")
    w.send(Focus("a", True))
    st = w.c.state()
    assert "plan" not in st and "voice_session" not in st
    assert [s for s in st["sessions"] if "locked" in s] == []


@pytest.mark.parametrize("voice", sorted(voices.IDS))
def test_any_of_the_five_voices_can_be_set_per_session_with_no_key(w, voice):
    w.start("a")
    assert w.send(SetVoice("a", voice)) == {"ok": True, "session": "a", "voice_id": voice}
    assert w.c.state()["sessions"][0]["voice_id"] == voice
    w.send(Focus("a", True))
    w.reply("a")
    assert spoken_voices(w) == {voice}


@pytest.mark.parametrize("voice", sorted(voices.IDS))
def test_any_configured_voice_speaks_with_no_key(w, voice):
    w.send(ConfigChanged(Config(voices={"de": voice}), []))
    w.start("a")
    w.send(Focus("a", True))
    w.reply("a", DE)
    assert spoken_voices(w) == {voice}


def test_a_session_speaks_in_its_own_voice_and_the_others_in_the_language_voice(w):
    w.start("a", "b")
    w.send(SetVoice("a", "anna"))
    w.send(Focus("a", True))
    w.reply("a")
    assert spoken_voices(w) == {"anna"}
    w.player.synth.calls.clear()
    w.send(Focus("b", True))
    w.reply("b", LATER)
    assert spoken_voices(w) == {"jane"}


def test_a_session_voice_can_be_cleared_and_unknown_sessions_are_refused(w):
    w.start("a")
    w.send(SetVoice("a", "anna"))
    assert w.send(SetVoice("a", None)) == {"ok": True, "session": "a", "voice_id": None}
    assert w.c.state()["sessions"][0]["voice_id"] is None
    assert w.send(SetVoice("zz", "anna"))["ok"] is False


def test_session_voices_survive_a_restart_and_go_with_a_revoked_session(w, tmp_path):
    w.start("a", "b")
    w.send(SetVoice("a", "anna"))
    w.send(SetVoice("b", "alba"))
    w.send(Revoke("b"))
    w.now += REVOKE_UNDO_S + 1
    w.send(Tick())
    again = restarted(tmp_path)
    again.handle(SessionStarted("a", {"cwd": "/x/a"}), w.now)
    assert again.state()["sessions"][0]["voice_id"] == "anna"
    assert json.loads((tmp_path / "settings.json").read_text())["session_voices"] == {"a": "anna"}


def test_a_voice_session_saved_before_d24_silences_nobody(tmp_path):
    """A settings.json from S11 still names a voice session and its cooldown: they mean nothing now."""
    (tmp_path / "settings.json").write_text(json.dumps(
        {"version": 1, "voice_session": "a", "voice_session_chosen": 999.0}))
    w = World(tmp_path)
    w.start("a", "b")
    w.send(Focus("b", True))
    assert w.reply("b")["spoken"] is True
