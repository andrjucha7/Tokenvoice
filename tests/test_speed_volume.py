"""Speed and volume settings (docs/scope.md, "Speed and volume").

One global speed (0.75x to 2x in quarter steps) and one global volume (10% to 100% in
10% steps). A change applies at once, even mid-reply, and survives a restart. Stepping
past either end does nothing.
"""

import pytest

from tokenvoice.conductor import Conductor, Focus, Speed, Volume
from tokenvoice.player import ManualOut, Player
from tokenvoice.store import Store
from tokenvoice.settings import SettingsFile
from tokenvoice.synth import ToneSynth

from test_conductor import World, w  # noqa: F401  (w is the fixture)


def test_defaults_are_normal_speed_and_full_volume(w):
    st = w.c.state()
    assert st["speed"] == 1.0 and st["volume"] == 100


def test_set_speed_applies_to_the_reply_now_speaking(w):
    w.start("a")
    w.send(Focus("a", True))
    w.reply("a")
    w.play(1)
    assert w.send(Speed(1.5)) == {"speed": 1.5}
    assert w.player.speed == 1.5 and w.c.state()["speed"] == 1.5


def test_speed_steps_and_stops_at_the_ends(w):
    assert w.send(Speed(step=+1)) == {"speed": 1.25}
    for _ in range(10):
        w.send(Speed(step=+1))
    assert w.c.state()["speed"] == 2.0
    for _ in range(10):
        w.send(Speed(step=-1))
    assert w.c.state()["speed"] == 0.75


@pytest.mark.parametrize("bad", [1.3, 0.5, 3, 0])
def test_speed_off_the_steps_is_refused(w, bad):
    res = w.send(Speed(bad))
    assert res["ok"] is False and "0.75" in res["reason"]
    assert w.c.state()["speed"] == 1.0


def test_set_volume_scales_the_player(w):
    assert w.send(Volume(70)) == {"volume": 70}
    assert w.player.volume == pytest.approx(0.7)
    assert w.c.state()["volume"] == 70


def test_volume_steps_and_stops_at_the_ends(w):
    assert w.send(Volume(step=+1)) == {"volume": 100}  # already at the top
    assert w.send(Volume(step=-1)) == {"volume": 90}
    for _ in range(20):
        w.send(Volume(step=-1))
    assert w.c.state()["volume"] == 10


@pytest.mark.parametrize("bad", [0, 5, 75, 110])
def test_volume_off_the_steps_is_refused(w, bad):
    res = w.send(Volume(bad))
    assert res["ok"] is False and "10" in res["reason"]
    assert w.c.state()["volume"] == 100


def test_speed_and_volume_survive_a_restart(tmp_path):
    def conductor():
        player = Player(ToneSynth(sample_rate=1000), ManualOut())
        return Conductor(player, Store(tmp_path), SettingsFile(tmp_path)), player

    c, _ = conductor()
    c.handle(Speed(1.75), 1.0)
    c.handle(Volume(40), 1.0)
    c, player = conductor()
    assert c.state()["speed"] == 1.75 and c.state()["volume"] == 40
    assert player.speed == 1.75 and player.volume == pytest.approx(0.4)
