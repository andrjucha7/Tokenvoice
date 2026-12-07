import json
import random

from tokenvoice.store import MAX_REPLY_BYTES, Store
from tokenvoice.textprep import prepare


def meta(sid, **kw):
    return {"id": sid, "cwd": f"/p/{sid}", "branch": "main", "harness": "claude", "terminal": "pane", **kw}


def add(store, sid, text, now):
    return store.add(meta(sid), text, prepare(text), now=now)


def test_add_and_get_round_trip(tmp_path):
    s = Store(tmp_path)
    r = add(s, "a", "# Done\nAll good.", now=100)
    got = s.get(r.id)
    assert got.text == "# Done\nAll good." and got.title == "Done" and got.lang == "en"
    assert got.session_id == "a" and got.created == 100


def test_survives_restart(tmp_path):
    r = add(Store(tmp_path), "a", "hello", now=1)
    assert Store(tmp_path).get(r.id).text == "hello"


def test_keeps_last_ten_per_session(tmp_path):
    s = Store(tmp_path)
    ids = [add(s, "a", f"reply {i}", now=i).id for i in range(13)]
    group = s.recent()[0]
    assert [r.id for r in group.replies] == list(reversed(ids[-10:]))
    assert s.get(ids[0]) is None


def test_truncates_huge_replies(tmp_path):
    s = Store(tmp_path)
    r = add(s, "a", "ü" * MAX_REPLY_BYTES, now=1)
    assert len(r.text.encode()) <= MAX_REPLY_BYTES and r.truncated


def test_recent_orders_sessions_by_latest_reply(tmp_path):
    s = Store(tmp_path)
    add(s, "a", "x", now=1)
    add(s, "b", "y", now=2)
    add(s, "a", "z", now=3)
    assert [g.session["id"] for g in s.recent()] == ["a", "b"]


def test_session_meta_updates_without_reply(tmp_path):
    s = Store(tmp_path)
    add(s, "a", "x", now=1)
    s.touch_session(meta("a", branch="feature"), now=5)
    assert s.recent()[0].session["branch"] == "feature"


def test_idle_sessions_expire_after_seven_days(tmp_path):
    s = Store(tmp_path)
    add(s, "old", "x", now=0)
    add(s, "new", "y", now=7 * 86400)
    s.prune(now=7 * 86400 + 1)
    assert [g.session["id"] for g in s.recent()] == ["new"]


def test_total_cap_evicts_oldest_first(tmp_path):
    s = Store(tmp_path, max_total_bytes=60_000)
    for i in range(6):
        add(s, f"s{i}", "x" * 20_000, now=i)
    assert s.total_bytes() <= 60_000
    alive = {g.session["id"] for g in s.recent()}
    assert "s5" in alive and "s0" not in alive


def test_caps_hold_after_every_write(tmp_path):
    rng = random.Random(7)
    s = Store(tmp_path, max_total_bytes=200_000)
    for t in range(300):
        add(s, f"s{rng.randrange(8)}", "y" * rng.randrange(1, 70_000), now=t * 3600)
        assert s.total_bytes() <= 200_000
        for g in s.recent():
            assert len(g.replies) <= 10
            assert all(len(r.text.encode()) <= MAX_REPLY_BYTES for r in g.replies)
            assert t * 3600 - g.session["last_active"] <= 7 * 86400


def test_corrupt_file_is_ignored(tmp_path):
    (tmp_path / "sessions").mkdir()
    (tmp_path / "sessions" / "bad.json").write_text("{not json")
    s = Store(tmp_path)
    add(s, "a", "ok", now=1)
    assert [g.session["id"] for g in s.recent()] == ["a"]


def test_unsafe_session_ids_stay_inside_root(tmp_path):
    s = Store(tmp_path / "root")
    add(s, "../../evil", "x", now=1)
    assert not (tmp_path / "evil.json").exists()
    assert json.loads(next((tmp_path / "root" / "sessions").iterdir()).read_text())


# Moving data over from the AgentVoice name


def test_old_data_folder_moves_to_tokenvoice_and_the_old_path_still_works(tmp_path):
    from tokenvoice.client import migrate_legacy_data

    old = tmp_path / "AgentVoice"
    (old / "hooks").mkdir(parents=True)
    (old / "token").write_text("t\n")
    new = tmp_path / "TokenVoice"

    assert migrate_legacy_data(new) is True
    assert (new / "token").read_text() == "t\n"
    assert old.is_symlink() and (old / "hooks").is_dir()  # an installed hook path keeps working


def test_migration_leaves_an_existing_tokenvoice_folder_alone(tmp_path):
    from tokenvoice.client import migrate_legacy_data

    (tmp_path / "AgentVoice").mkdir()
    (tmp_path / "AgentVoice" / "token").write_text("old")
    new = tmp_path / "TokenVoice"
    new.mkdir()

    assert migrate_legacy_data(new) is False
    assert not (new / "token").exists()
    (tmp_path / "empty").mkdir()
    assert migrate_legacy_data(tmp_path / "empty" / "TokenVoice") is False  # nothing to move


def test_limits_from_config_apply_at_once_and_after_every_write(tmp_path):
    s = Store(tmp_path)
    for i in range(4):
        add(s, f"s{i}", "x" * 20_000, now=i * 86400)
    s.set_limits(max_total_bytes=81_000, idle_s=2 * 86400)
    s.prune(now=3 * 86400)
    assert s.total_bytes() <= 81_000
    assert {g.session["id"] for g in s.recent()} == {"s2", "s3"}
    add(s, "s4", "y" * 20_000, now=3 * 86400)
    assert s.total_bytes() <= 81_000
    add(s, "s5", "z", now=6 * 86400)
    assert all(6 * 86400 - g.session["last_active"] <= 2 * 86400 for g in s.recent())
